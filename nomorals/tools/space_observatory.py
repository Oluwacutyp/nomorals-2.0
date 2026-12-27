"""Space observatory: the astronomy / orbital department.

Nomorals had Earth-systems (planetary_observatory, PR55),
ocean/tides/ephemeris + food (ocean_food, PR59) and route/place/
chemistry/transit organs, but no space department: no satellite
position or pass prediction, no launch manifest, no near-Earth
object close approaches, no space weather, no exoplanet catalog
anywhere in the tree. This organ is that department, composed
from keyless public rungs plus local orbital mechanics, provenance
on every row, rung-down named, never invented:

- ``status`` / ``sources`` — rung vocabulary, caps, no network.
- ``iss`` — ISS position propagated locally (two-body Kepler) from
  CelesTrak GP mean elements, epoch age and model limits named;
  with an observer point: range/azimuth/elevation now plus visible
  pass prediction over a bounded window. If the elements rung is
  down, position-only fallback to wheretheiss.at, named as such;
  passes are never faked from a position-only rung.
- ``launches`` — Launch Library 2 upcoming launches: NET, status,
  provider, pad/location, mission, orbit, countdown.
- ``neo`` — NASA/JPL SBDB close-approach data: designation, date,
  distance (AU/km/lunar), relative velocity, absolute magnitude
  with a labelled albedo-bracket diameter estimate.
- ``solar`` — NOAA SWPC space weather: planetary Kp observed +
  forecast, geomagnetic G-scale, solar-wind speed, IMF Bt/Bz,
  latest alerts, Kp aurora heuristic labelled as heuristic.
- ``exoplanet`` — NASA Exoplanet Archive (pscomppars) search by
  host/planet name, or most recent discoveries: orbital period,
  radius, mass, distance (pc and ly).
- ``sky_brief`` — iss + solar + neo + launches composed; failed
  rungs named in ``rungs_failed``, never silent.
- ``satellite`` — any catalogued object by NORAD id (or a named
  alias: hubble, tiangong, noaa-19, terra, aqua, landsat-8/9,
  goes-16/18, suomi-npp) propagated from CelesTrak GP elements
  with the same Kepler + secular-J2 model as ``iss``, plus
  orbital-regime classification, perigee/apogee, observer view
  and pass prediction. No position-only fallback exists for
  arbitrary ids, so an elements-rung failure is named, not
  papered over.
- ``moon`` — local low-precision lunar computation (truncated
  Meeus series, no network): phase name, illumination, age,
  distance, ecliptic longitude/latitude, RA/Dec, next
  quarter/new/full times, observer azimuth/elevation. Model
  accuracy named; not ephemeris-grade.
- ``meteors`` — local meteor-shower calendar (curated IMO-style
  table, no network): active/upcoming major showers in a
  bounded window, peak date, activity window, radiant, typical
  ZHR, entry velocity, parent body, moon illumination at peak
  computed locally, radiant alt-az for an observer point.
  Peak dates are typical-year values, named approximate.
- ``planets`` — local Keplerian ephemeris (JPL approximate
  Keplerian elements, Mercury–Neptune, no network): geocentric
  RA/Dec, ecliptic longitude/latitude and tropical zodiac sign,
  distance, elongation east/west of the Sun, phase illumination,
  angular diameter, observer alt-az plus Sun-altitude darkness
  assessment. Accuracy named; not ephemeris-grade.
- ``eclipses`` — local eclipse *candidates* computed by scanning
  true syzygies (Moon–Sun elongation 0/180°) and the Moon's
  ecliptic latitude (node proximity) at syzygy, no network.
  Kind/type/likelihood are model tiers, timing approximate to
  hours; this is not an eclipse catalog and marginal candidates
  may not occur, all named in output.
- ``stars`` — local bright-star catalog (40 stars, J2000
  coordinates precessed approximately to date, no network):
  magnitude, constellation, spectral type, approximate distance,
  observer alt-az and darkness assessment; search by star or
  constellation name.
- ``constellations`` — local catalog of 39 major
  constellations (of 88 IAU): centre RA/Dec precessed to date,
  area, brightest star, best evening month, observer centre
  alt-az, circumpolar/never-rises assessment. Centres are
  representative points, not IAU boundaries, named.
- ``deep_sky`` — local bright-Messier catalog (36 of 110):
  type, constellation, magnitude/size/distance approximate,
  observer alt-az + darkness, Moon separation/interference.
  Search by designation (M31), name, type, or constellation.
- ``sun`` — local Keplerian Sun: RA/Dec, ecliptic longitude,
  distance, angular diameter, equation of time, subsolar
  point; with an observer: alt-az, darkness, and the UTC
  date's sunrise/sunset/civil/nautical/astronomical twilight
  crossings, day length, solar noon, polar day/night named.
- ``seasons`` — local astronomical calendar: equinox/solstice
  instants by Sun-longitude bisection and perihelion/aphelion
  by Earth-distance extremum scan in a bounded window, current
  astronomical season both hemispheres. Hours-class, named.
- ``people_in_space`` — Launch Library 2 astronauts currently
  in space (``in_space=true``): agency, status/type,
  nationality, flight/landing counts, cumulative time in space
  and EVA time when published (duration parsed, raw preserved,
  unparseable named null). Page cap and truncation named;
  anonymous tier is rate-limited, rung-down named.
- ``stations`` — Launch Library 2 space stations: status,
  type, founded/deorbited, owners, active expeditions when
  published, description truncated named. Active stations
  first; nulls never filled.
- ``conjunctions`` — local close-approach scan of planet pairs,
  planet-Moon and planet-Sun over a bounded window (sampled,
  minima refined by ternary search, of-date frames): closest
  separation/time, kind thresholds named, observer alt-az and
  darkness at closest approach, closest-in-window always
  reported even when no event clears the threshold. Inherited
  ephemeris accuracy named; not an almanac.
- ``observing_plan`` — local ranked tonight plan for an
  observer point: next astronomical-night window in 36h
  (white nights / polar regimes named, darkest window used),
  planets + Moon + bright stars + bright Messier + major
  constellations scored transparently (best altitude in the
  window, brightness proxy, Moon-interference penalty; every
  component published). Weather, light pollution and horizon
  obstruction are not assessed, named.
- ``comets`` — NASA/JPL SBDB close approaches restricted to
  comets (``kind=c``, fullname): designation/full name, date,
  distance (AU/km/lunar) with published min/max uncertainty
  width, relative/infinity velocity, timing sigma. Comet H is
  a total magnitude, so no asteroid albedo diameter estimate
  is derived from it — named, never invented. Close approach
  is not perihelion and not a brightness/visibility forecast.
- ``aurora`` — NOAA SWPC planetary Kp forecast blocks in a
  bounded horizon: Kp, published NOAA scale, derived G-scale,
  a labelled Kp-to-latitude aurora heuristic (geographic
  latitude stands in for geomagnetic, named), and with an
  observer point the local Sun elevation/darkness at each
  block midpoint plus a transparent plausibility verdict.
  Cloud, Moon and light pollution are not assessed, named;
  a heuristic is never presented as a sighting guarantee.
- ``space_weather_alerts`` — NOAA SWPC alert/watch/warning
  messages parsed in depth: message code, serial and
  continuation chain, class, NOAA R/S/G scale, validity /
  threshold / synoptic fields as published, age, counts by
  class and scale. Issued messages, not a guarantee of
  current conditions; malformed rows skipped and counted.
- ``launch_windows`` — Launch Library 2 upcoming launches in
  detailed mode, window-first: window start/end/duration/
  state (open now / upcoming / closed as published),
  instantaneous windows, NET inside its window, NET
  precision honesty, probability and weather concerns as
  published (nulls named, never filled), pad coordinates.
- ``launch_detail`` — one Launch Library 2 launch by UUID:
  rocket configuration, mission description, pad coordinates,
  probability/weather/hold fields when the rung publishes them,
  webcast/info URL counts. UUID shape guarded.
- ``close_approach_detail`` — NASA/JPL SBDB close approaches
  for one designation in a bounded window (cad.api des=,
  fullname): dated approaches with distance min/max
  uncertainty width, relative/infinity velocity, timing
  sigma, closest + next named; diameter only the labelled
  H/albedo-bracket estimate, never a measurement.
- ``flare_activity`` — NOAA SWPC GOES primary X-ray flux
  (1-day product, keyless): long-channel (0.1-0.8nm) series
  in a bounded window, latest/peak, flare class derived
  from published flux thresholds and labelled derived,
  counts at/above C and M class; measured flux, not a
  flare-event catalog, malformed rows counted.
- ``satellite_search`` — CelesTrak GP elements by name
  search (keyless): matching objects with NORAD id, epoch
  age, period, inclination, eccentricity, perigee/apogee
  and orbital regime; invalid element rows counted and
  skipped named, page cap named, broad searches that
  exceed the rung size cap fail named at the rung.
- ``ask`` — plain words: "where is the iss", "iss passes at
  6.45, 3.39 next 24 hours", "where is hubble", "satellite
  20580 passes at 6.45, 3.39", "moon phase", "meteor showers
  next 60 days", "next launches", "launch detail <uuid>",
  "where is jupiter", "planets tonight at 6.45, 3.39",
  "next eclipse", "solar eclipses next 730 days", "bright stars
  at 6.45, 3.39", "stars in orion", "where is sirius",
  "constellations tonight at 6.45, 3.39", "is orion up at
  6.45, 3.39", "deep sky tonight at 6.45, 3.39", "messier 31",
  "andromeda galaxy", "sunrise at 6.45, 3.39", "day length at
  6.45, 3.39", "next solstice", "when is the equinox",
  "who is in space", "people in space", "space stations",
  "conjunctions next 90 days", "jupiter conjunctions",
  "observing plan at 6.45, 3.39",
  "comets near earth next 180 days", "aurora tonight at
  64.1, -21.9", "northern lights next 48 hours",
  "space weather alerts", "geomagnetic warnings",
  "launch windows", "launch windows for spacex",
  "what can i see tonight at 6.45, 3.39",
  "asteroids near earth next 14 days", "space weather",
  "exoplanets for TRAPPIST-1", "sky brief at 6.45, 3.39",
  "close approaches for 99942 next 366 days",
  "solar flares last 24 hours", "satellite search goes",
  "proton flux last 24 hours", "solar regions",
  "satellite group stations", "electron flux last 24 hours",
  "dst index last 7 days", "fireballs last 365 days",
  "goes magnetometer last 24 hours",
  "solar radio flux last 30 days", "noaa scales",
  "differential proton flux last 24 hours",
  "differential electron flux last 24 hours",
  "planetary k index minute last 6 hours",
  "latest xray flare", "solar cycle observed",
  "solar cycle predicted", "aurora ovation",
  "xray flares 7 day", "solar probabilities",
  "secondary xray flare latest", "electron flux 3 day",
  "10cm flux summary", "proton flux 3 day",
  "boulder k index minute",
  "secondary electron flux",
  "secondary proton flux",
  "secondary magnetometer",
  "secondary xray flux",
  "differential electron flux 3 day",
  "magnetometer 3 day",
  "secondary differential proton flux",
  "secondary magnetometer 3 day",
  "secondary proton flux 3 day",
  "secondary differential electron flux",
  "secondary electron flux 3 day",
  "secondary differential electron flux 3 day",
  "secondary xray flares 7 day",
  "sentry impacts", "scout neocp",
  "sunspot report", "xray flux 6 hour",
  "proton flux 6 hour", "magnetometer 6 hour",
  "electron flux 6 hour",
  "differential electron flux 6 hour",
  "differential proton flux 6 hour",
  "secondary electron flux 6 hour",
  "secondary proton flux 6 hour",
  "secondary magnetometer 6 hour",
  "secondary differential electron flux 6 hour",
  "secondary differential proton flux 6 hour",
  "secondary xray flux 6 hour",
  "rtsw ephemerides", "tracked satellites",
  "coordinates lookup 6.45, 3.39",
  "satellite catalog entry 25544",
  "solar edited events", "small body query",
  "satellite positions 25544",
  "satellite catalog group stations",
  "stellar hosts", "xray flux 1 day",
  "nearest planets", "small body class apo",
  "temperate planets", "multiplanet systems",
  "small body group pha", "transit timing planets",
  "eclipse timing planets",
  "orbital brightness planets".

Every row carries provenance {source, retrieved_at, rung,
evidence}; evidence is "live" only when the default network
fetcher served it — an injected fetcher is always labelled
"injected_fixture", so fixture data can never claim to be live.
Caps refuse named, never clamp. Network rungs are allowlist-host
only, https only, size-capped, timed out, injectable for tests.
No API keys anywhere: every rung is keyless (NASA APOD was
rejected for this organ precisely because it needs a key).
"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

__all__ = ["space_observatory", "parse_ask", "register", "ACTIONS",
           "propagate_iss", "kepler_eccentric_anomaly",
           "moon_state", "SATELLITE_ALIASES", "planet_state",
           "PLANET_NAMES", "BRIGHT_STAR_NAMES",
           "CONSTELLATION_NAMES", "DEEP_SKY_NAMES"]

ACTIONS = ("status", "sources", "iss", "launches", "neo",
           "solar", "exoplanet", "sky_brief", "satellite",
           "moon", "meteors", "launch_detail", "planets",
           "eclipses", "stars", "constellations", "deep_sky",
           "sun", "seasons", "people_in_space", "stations",
           "conjunctions", "observing_plan", "comets",
           "aurora", "space_weather_alerts",
           "launch_windows", "asteroid_detail",
           "solar_wind_detail", "station_passes",
           "close_approach_detail", "flare_activity",
           "satellite_search", "proton_flux",
           "solar_regions", "satellite_group",
           "electron_flux", "geomagnetic_dst", "fireballs",
           "goes_magnetometer", "solar_radio_flux",
           "noaa_scales", "differential_proton_flux",
           "differential_electron_flux",
           "planetary_k_minute", "xray_flare_latest",
           "solar_cycle_observed",
           "solar_cycle_predicted", "aurora_ovation",
           "xray_flares_7day", "solar_probabilities",
           "xray_flare_latest_secondary",
           "electron_flux_3day", "solar_flux_10cm",
           "proton_flux_3day", "boulder_k_minute",
           "electron_flux_secondary",
           "proton_flux_secondary",
           "magnetometer_secondary",
           "xray_flux_secondary",
           "differential_electron_flux_3day",
           "magnetometer_3day",
           "differential_proton_flux_secondary",
           "magnetometer_secondary_3day",
           "proton_flux_secondary_3day",
           "differential_electron_flux_secondary",
           "electron_flux_secondary_3day",
           "differential_electron_flux_secondary_3day",
           "xray_flares_7day_secondary",
           "sentry_impacts", "scout_neocp",
           "sunspot_report",
           "xray_flux_6hour", "proton_flux_6hour",
           "magnetometer_6hour",
           "electron_flux_6hour",
           "differential_electron_flux_6hour",
           "differential_proton_flux_6hour",
           "electron_flux_secondary_6hour",
           "proton_flux_secondary_6hour",
           "magnetometer_secondary_6hour",
           "differential_electron_flux_secondary_6hour",
           "differential_proton_flux_secondary_6hour",
           "xray_flux_secondary_6hour",
           "rtsw_ephemerides", "tracked_satellites",
           "coordinates_lookup",
           "satellite_catalog_entry",
           "solar_edited_events", "small_body_query",
           "satellite_positions",
           "satellite_catalog_group", "stellar_hosts",
           "xray_flux_1day", "nearest_planets",
           "small_body_class",
           "temperate_planets",
           "multiplanet_systems",
           "small_body_group",
           "hot_jupiters",
           "binary_star_hosts",
           "small_body_kind",
           "eccentric_planets",
           "super_earth_planets",
           "imaged_planets",
           "microlensing_planets",
           "pulsar_timing_planets",
           "astrometry_planets",
           "transit_timing_planets",
           "eclipse_timing_planets",
           "orbital_brightness_planets",
           "ask")
MAX_CONJUNCTION_DAYS = 366
MAX_COMET_DAYS = 366
MAX_AURORA_HOURS = 72
MAX_ALERT_DAYS = 30
MAX_SOLAR_WIND_HOURS = 1
MAX_STATION_PASS_HOURS = 72
MAX_CLOSE_APPROACH_DAYS = 366
MAX_FLARE_HOURS = 24
MAX_PROTON_HOURS = 24
MAX_ELECTRON_HOURS = 24
MAX_DST_DAYS = 7
MAX_FIREBALL_DAYS = 3660
MAX_MAGNETOMETER_HOURS = 24
MAX_RADIO_FLUX_DAYS = 60
MAX_DIFFERENTIAL_HOURS = 24
MAX_K_MINUTE_HOURS = 24
MAX_LIMIT = 25
MAX_QUERY = 200
MAX_NEO_DAYS = 60
MAX_METEOR_DAYS = 366
MAX_ECLIPSE_DAYS = 1095
MAX_PASS_HOURS = 72
MAX_PASSES = 10
MAX_NORAD_ID = 999999
# Named objects resolvable without a catalog search rung. Ids are
# the public NORAD catalog numbers; the elements rung remains the
# arbiter — an alias whose object has decayed fails named there.
SATELLITE_ALIASES = {
    "iss": 25544, "zarya": 25544,
    "hubble": 20580, "hst": 20580,
    "tiangong": 48274, "css": 48274, "tianhe": 48274,
    "noaa-19": 33591, "noaa19": 33591,
    "terra": 25994, "aqua": 27424,
    "suomi-npp": 37849, "npp": 37849,
    "landsat-8": 39084, "landsat8": 39084,
    "landsat-9": 49260, "landsat9": 49260,
    "goes-16": 41866, "goes16": 41866,
    "goes-18": 51850, "goes18": 51850,
}
EARTH_RADIUS_KM = 6371.0
MU_EARTH_KM3_S2 = 398600.4418
AU_KM = 149597870.7
LUNAR_KM = 384400.0
PC_LY = 3.26156
ALLOWED_HOSTS = frozenset({
    "celestrak.org",
    "api.wheretheiss.at",
    "ll.thespacedevs.com",
    "ssd-api.jpl.nasa.gov",
    "services.swpc.noaa.gov",
    "exoplanetarchive.ipac.caltech.edu",
})
_SOURCES = {
    "iss": "CelesTrak GP mean elements (keyless) + local "
           "two-body Kepler propagation; fallback "
           "wheretheiss.at position (keyless)",
    "launches": "Launch Library 2 (thespacedevs, keyless; "
                "anonymous tier is rate-limited)",
    "neo": "NASA/JPL SBDB Close Approach Data API (keyless)",
    "solar": "NOAA SWPC planetary Kp / solar-wind summary / "
             "alerts (keyless)",
    "exoplanet": "NASA Exoplanet Archive TAP pscomppars "
                 "(keyless, composite parameters)",
    "sky_brief": "local composition over iss/solar/neo/launches",
    "satellite": "CelesTrak GP mean elements by NORAD id "
                 "(keyless) + local Kepler/J2 propagation",
    "moon": "local truncated-Meeus lunar computation "
            "(no network; low precision, named)",
    "meteors": "local curated major-shower calendar "
               "(IMO-style typical-year values; no network) "
               "+ local moon illumination at peak",
    "launch_detail": "Launch Library 2 launch detail by UUID "
                     "(thespacedevs, keyless; anonymous tier "
                     "is rate-limited)",
    "planets": "local Keplerian ephemeris from JPL approximate "
               "Keplerian elements (Mercury-Neptune; no "
               "network; accuracy named)",
    "eclipses": "local syzygy + lunar-node-proximity scan over "
                "the truncated-Meeus moon series (no network; "
                "candidates, not a catalog)",
    "stars": "local bright-star catalog, J2000 coordinates "
             "precessed approximately to date (no network)",
    "constellations": "local catalog of 39 major "
                      "constellations, centre coordinates "
                      "precessed approximately to date "
                      "(no network; centres, not IAU "
                      "boundaries)",
    "deep_sky": "local bright-Messier catalog, J2000 "
                "coordinates precessed approximately to "
                "date (no network)",
    "sun": "local Keplerian Sun from JPL approximate Earth "
           "elements + geometric sunrise/twilight crossings "
           "(no network; accuracy named)",
    "seasons": "local Sun-longitude bisection + Earth-"
               "distance extremum scan (no network; "
               "hours-class, not an almanac)",
    "people_in_space": "Launch Library 2 astronauts "
                       "in_space=true (thespacedevs, "
                       "keyless; anonymous tier is "
                       "rate-limited)",
    "stations": "Launch Library 2 space stations "
                "(thespacedevs, keyless; anonymous tier "
                "is rate-limited)",
    "conjunctions": "local planet/Moon/Sun close-approach "
                    "scan over the Keplerian planet + "
                    "truncated-Meeus moon series "
                    "(no network; accuracy named)",
    "observing_plan": "local composition over planets/moon/"
                      "stars/deep_sky/constellations + "
                      "Sun-darkness window (no network; "
                      "ranking heuristic published)",
    "comets": "NASA/JPL SBDB Close Approach Data API, "
              "comets only (kind=c, keyless)",
    "aurora": "NOAA SWPC planetary Kp forecast (keyless) + "
              "local Sun-darkness computation; Kp-latitude "
              "aurora rule is a labelled heuristic",
    "space_weather_alerts": "NOAA SWPC alerts product "
                            "(keyless); issued messages "
                            "parsed, validity as published",
    "launch_windows": "Launch Library 2 upcoming launches, "
                      "detailed mode (thespacedevs, keyless; "
                      "anonymous tier is rate-limited)",
    "asteroid_detail": "NASA/JPL SBDB object lookup "
                       "(sbdb.api, keyless): orbit class, "
                       "elements, MOID, physical parameters "
                       "as published",
    "solar_wind_detail": "NOAA SWPC propagated solar wind "
                         "series (keyless): speed, density, "
                         "temperature, IMF Bz/Bt at L1 "
                         "propagated to Earth",
    "station_passes": "local composition over ISS/Tiangong/"
                      "Hubble CelesTrak elements + Kepler "
                      "pass prediction (keyless rung)",
    "close_approach_detail": "NASA/JPL SBDB Close Approach "
                             "Data API by designation "
                             "(cad.api des=, keyless)",
    "flare_activity": "NOAA SWPC GOES primary X-ray flux "
                      "1-day product (keyless); flare "
                      "class derived from published flux "
                      "thresholds, labelled derived",
    "satellite_search": "CelesTrak GP mean elements by "
                        "name search (keyless) + local "
                        "orbital-regime classification",
    "proton_flux": "NOAA SWPC GOES primary integral proton "
                   "flux 1-day product (keyless); NOAA "
                   "S-scale derived from >=10 MeV flux "
                   "thresholds, labelled derived",
    "solar_regions": "NOAA SWPC solar regions product "
                     "(keyless): active-region area, spot "
                     "and magnetic class, flare-event "
                     "counts and probabilities as "
                     "published for the latest observed "
                     "date in the product",
    "satellite_group": "CelesTrak GP mean elements by "
                       "closed group allowlist (keyless) "
                       "+ local orbital-regime "
                       "classification",
    "electron_flux": "NOAA SWPC GOES primary integral "
                     "electron flux 1-day product "
                     "(keyless); >=1000 pfu charging-"
                     "threshold sample count derived "
                     "here, labelled derived",
    "geomagnetic_dst": "NOAA SWPC Kyoto Dst index "
                       "product (keyless, hourly nT); "
                       "storm class derived here from "
                       "published Dst thresholds, "
                       "labelled derived",
    "fireballs": "NASA/JPL SSD Fireball Data API "
                 "(keyless): bolide date, radiated "
                 "energy, impact energy, location, "
                 "altitude and velocity as published; "
                 "null velocity stays null, never "
                 "invented",
    "goes_magnetometer": "NOAA SWPC GOES primary "
                         "magnetometers 1-day product "
                         "(keyless): He/Hp/Hn/total field "
                         "in nT and arcjet flag as "
                         "published; means/range derived "
                         "here, labelled derived",
    "solar_radio_flux": "NOAA SWPC F10.7 cm solar radio "
                        "flux product (keyless, 2800 MHz): "
                        "flux, reporting schedule and "
                        "90-day mean as published, null "
                        "mean stays null; mean/max derived "
                        "here, labelled derived",
    "noaa_scales": "NOAA SWPC NOAA scales product "
                   "(keyless): current and forecast R/S/G "
                   "scale, text and probabilities as "
                   "published, nulls stay null; maxima "
                   "derived here, labelled derived",
    "differential_proton_flux": "NOAA SWPC GOES primary "
                   "differential proton flux 1-day "
                   "product (keyless): channel, energy "
                   "band, flux and yaw-flip flag as "
                   "published; max/mean derived here, "
                   "labelled derived",
    "differential_electron_flux": "NOAA SWPC GOES "
                   "primary differential electron flux "
                   "1-day product (keyless): energy "
                   "channel and flux as published; "
                   "max/mean derived here, labelled "
                   "derived",
    "planetary_k_minute": "NOAA SWPC planetary K index "
                   "1-minute product (keyless): kp "
                   "index, estimated kp and kp label "
                   "as published; max/mean and "
                   "Kp>=5 sample count derived here, "
                   "labelled derived",
    "xray_flare_latest": "NOAA SWPC GOES primary X-ray "
                   "flares latest product (keyless): "
                   "current/begin/max/end class and "
                   "times as published; duration "
                   "derived here, labelled derived",
    "solar_cycle_observed": "NOAA SWPC observed solar "
                   "cycle indices (keyless, monthly): "
                   "sunspot number and F10.7 as "
                   "published, -1 sentinel stays null; "
                   "maxima derived here, labelled "
                   "derived",
    "solar_cycle_predicted": "NOAA SWPC predicted solar "
                   "cycle product (keyless, monthly): "
                   "predicted/high/low sunspot number "
                   "and F10.7 as published; spread "
                   "derived here, labelled derived",
    "aurora_ovation": "NOAA SWPC OVATION aurora latest "
                   "product (keyless): observation/"
                   "forecast times and [longitude, "
                   "latitude, aurora probability] "
                   "grid as published; top cells and "
                   "threshold counts derived here, "
                   "labelled derived",
    "xray_flares_7day": "NOAA SWPC GOES primary X-ray "
                   "flares 7-day product (keyless): "
                   "flare begin/max/end class and "
                   "times as published; duration and "
                   "class-letter counts derived here, "
                   "labelled derived",
    "solar_probabilities": "NOAA SWPC solar probabilities "
                   "product (keyless, daily): C/M/X "
                   "flare and >=10 MeV proton 1/2/3-"
                   "day probabilities and polar cap "
                   "absorption as published; maxima "
                   "derived here, labelled derived",
    "xray_flare_latest_secondary":
        "NOAA SWPC GOES secondary latest X-ray flare "
        "event product (keyless): current/begin/max/"
        "end class and times as published, null "
        "current_ratio stays null; duration derived "
        "here, labelled derived; secondary satellite "
        "cross-check, not the primary catalog",
    "electron_flux_3day":
        "NOAA SWPC GOES primary integral electrons "
        "3-day product (keyless): >=2 MeV flux series "
        "as published; latest/peak and >=1000 pfu "
        "count derived here, labelled derived",
    "solar_flux_10cm": "NOAA SWPC 10cm flux summary "
                       "product (keyless): latest "
                       "published flux and time_tag as "
                       "published; a summary value, not "
                       "the F10.7 daily series",
    "proton_flux_3day":
        "NOAA SWPC GOES primary integral protons "
        "3-day product (keyless): flux by energy "
        "channel as published, null flux stays null; "
        "max and >=10 MeV >=10 pfu (S1 threshold) "
        "row count derived here, labelled derived",
    "boulder_k_minute":
        "NOAA SWPC Boulder K index 1-minute product "
        "(keyless): local Boulder k_index as "
        "published, null stays null; max/mean and "
        "k>=5 count derived here, labelled derived; "
        "a local index, not planetary Kp",
    "electron_flux_secondary":
        "NOAA SWPC GOES secondary integral electrons "
        "1-day product (keyless): >=2 MeV flux series "
        "as published, null flux stays null; max and "
        ">=1000 pfu count derived here, labelled "
        "derived; secondary satellite cross-check, "
        "not the primary series",
    "proton_flux_secondary":
        "NOAA SWPC GOES secondary integral protons "
        "1-day product (keyless): flux by energy "
        "channel as published, null flux stays null; "
        "max and >=10 MeV >=10 pfu (S1 threshold) "
        "row count derived here, labelled derived; "
        "secondary cross-check, not primary",
    "magnetometer_secondary":
        "NOAA SWPC GOES secondary magnetometers "
        "1-day product (keyless): He/Hp/Hn/total "
        "field as published, nulls stay null; max "
        "total and arcjet-flag row count derived "
        "here, labelled derived; secondary "
        "cross-check, not the primary series",
    "xray_flux_secondary":
        "NOAA SWPC GOES secondary xrays 1-day "
        "product (keyless): flux/observed_flux/"
        "electron_correction by energy band as "
        "published, nulls stay null; max flux and "
        "energy list derived here, labelled "
        "derived; secondary cross-check, not the "
        "primary flare-activity series",
    "differential_electron_flux_3day":
        "NOAA SWPC GOES primary differential-"
        "electrons 3-day product (keyless): flux "
        "by energy as published, null flux stays "
        "null; max flux and energy list derived "
        "here, labelled derived; differential "
        "flux is not integral flux",
    "magnetometer_3day":
        "NOAA SWPC GOES primary magnetometers "
        "3-day product (keyless): He/Hp/Hn/total "
        "field as published, nulls stay null; max "
        "total and arcjet-flag row count derived "
        "here, labelled derived; 3-day primary "
        "series",
    "differential_proton_flux_secondary":
        "NOAA SWPC GOES secondary differential-"
        "protons 1-day product (keyless): flux by "
        "energy channel as published, null flux "
        "stays null; max flux, energy/channel "
        "lists derived here, labelled derived; "
        "secondary cross-check, differential flux "
        "is not integral flux",
    "magnetometer_secondary_3day":
        "NOAA SWPC GOES secondary magnetometers "
        "3-day product (keyless): He/Hp/Hn/total "
        "field as published, nulls stay null; max "
        "total and arcjet-flag row count derived "
        "here, labelled derived; secondary "
        "cross-check, not the primary series",
    "proton_flux_secondary_3day":
        "NOAA SWPC GOES secondary integral "
        "protons 3-day product (keyless): flux by "
        "energy channel as published, null flux "
        "stays null; max and >=10 MeV >=10 pfu "
        "(S1 threshold) row count derived here, "
        "labelled derived; secondary cross-check, "
        "not primary",
    "differential_electron_flux_secondary":
        "NOAA SWPC GOES secondary differential-"
        "electrons 1-day product (keyless): flux "
        "by energy as published, null flux stays "
        "null; max flux and energy list derived "
        "here, labelled derived; secondary "
        "cross-check, differential flux is not "
        "integral flux",
    "electron_flux_secondary_3day":
        "NOAA SWPC GOES secondary integral "
        "electrons 3-day product (keyless): flux "
        "by energy channel as published, null flux "
        "stays null; max and energy list derived "
        "here, labelled derived; secondary "
        "cross-check, not the primary series",
    "differential_electron_flux_secondary_3day":
        "NOAA SWPC GOES secondary differential-"
        "electrons 3-day product (keyless): flux "
        "by energy as published, null flux stays "
        "null; max flux and energy list derived "
        "here, labelled derived; secondary "
        "cross-check, differential flux is not "
        "integral flux",
    "xray_flares_7day_secondary":
        "NOAA SWPC GOES secondary xray-flares "
        "7-day product (keyless): flare classes "
        "and times as published, null max_ratio "
        "stays null; duration, class-letter counts "
        "and maximum flux derived here, labelled "
        "derived; secondary cross-check, not "
        "primary",
    "sentry_impacts":
        "NASA/JPL Sentry impact-monitoring table "
        "(keyless): designation, diameter, impact "
        "probability and Palermo scales as "
        "published, nulls stay null; ordering by "
        "impact probability and maxima derived "
        "here, labelled derived; a published "
        "probability is not a predicted impact",
    "scout_neocp":
        "NASA/JPL Scout NEOCP candidate table "
        "(keyless): object name, NEO/PHA scores, "
        "rating and close-approach distance as "
        "published, null rating/vInf/caDist stay "
        "null; ordering and score maxima derived "
        "here, labelled derived; candidates are "
        "unconfirmed, not catalogued asteroids",
    "sunspot_report":
        "NOAA SWPC sunspot report (keyless): "
        "observatory, region, location, area and "
        "spot/magnetic class as published, nulls "
        "stay null; region/observatory lists and "
        "maximum area derived here, labelled "
        "derived; station reports, not a "
        "consolidated region catalog",
    "xray_flux_6hour":
        "NOAA SWPC GOES primary xrays 6-hour "
        "product (keyless): flux, observed flux "
        "and electron correction by energy band "
        "as published, nulls stay null; maximum "
        "flux and energy list derived here, "
        "labelled derived; a flare class is not "
        "declared here",
    "proton_flux_6hour":
        "NOAA SWPC GOES primary integral-protons "
        "6-hour product (keyless): flux by energy "
        "channel as published, null flux stays "
        "null; maximum, energy list and S1-"
        "threshold row count derived here, "
        "labelled derived; an S-scale event is "
        "not declared here",
    "magnetometer_6hour":
        "NOAA SWPC GOES primary magnetometers "
        "6-hour product (keyless): He/Hp/Hn/total "
        "and arcjet flag as published, nulls stay "
        "null; maximum/mean total and arcjet row "
        "count derived here, labelled derived",
    "electron_flux_6hour":
        "NOAA SWPC GOES primary integral-electrons "
        "6-hour product (keyless): flux by energy "
        "channel as published, null flux stays "
        "null; maximum and >=1000 pfu row count "
        "derived here, labelled derived; charging "
        "risk is not assessed here",
    "differential_electron_flux_6hour":
        "NOAA SWPC GOES primary differential-"
        "electrons 6-hour product (keyless): flux "
        "by energy as published, nulls stay null; "
        "maximum flux and energy list derived "
        "here, labelled derived; differential "
        "flux is not integral flux",
    "differential_proton_flux_6hour":
        "NOAA SWPC GOES primary differential-"
        "protons 6-hour product (keyless): flux by "
        "energy channel with yaw_flip as "
        "published, nulls stay null; maximum flux "
        "and energy/channel lists derived here, "
        "labelled derived; differential flux is "
        "not integral flux",
    "electron_flux_secondary_6hour":
        "NOAA SWPC GOES secondary integral-electrons "
        "6-hour product (keyless): flux by energy "
        "channel as published, null flux stays "
        "null; maximum and >=1000 pfu row count "
        "derived here, labelled derived; secondary "
        "satellite cross-check, not primary, and "
        "charging risk is not assessed here",
    "proton_flux_secondary_6hour":
        "NOAA SWPC GOES secondary integral-protons "
        "6-hour product (keyless): flux by energy "
        "channel as published, nulls stay null; "
        "maximum, energy list and >=10 MeV >=10 pfu "
        "S1-threshold row count derived here, "
        "labelled derived; secondary cross-check, "
        "not primary, and an S-scale event is not "
        "declared here",
    "magnetometer_secondary_6hour":
        "NOAA SWPC GOES secondary magnetometers "
        "6-hour product (keyless): He/Hp/Hn/total "
        "and arcjet flag as published, nulls stay "
        "null; maximum/mean total and arcjet row "
        "count derived here, labelled derived; "
        "secondary cross-check, not primary",
    "differential_electron_flux_secondary_6hour":
        "NOAA SWPC GOES secondary differential-"
        "electrons 6-hour product (keyless): flux by "
        "energy channel as published, nulls stay "
        "null; maximum and energy list derived "
        "here, labelled derived; secondary "
        "cross-check, not primary, and differential "
        "flux is not integral flux",
    "differential_proton_flux_secondary_6hour":
        "NOAA SWPC GOES secondary differential-"
        "protons 6-hour product (keyless): flux by "
        "energy channel with channel/yaw_flip as "
        "published, nulls stay null; maximum, "
        "energy and channel lists derived here, "
        "labelled derived; secondary cross-check, "
        "not primary, and differential flux is not "
        "integral flux",
    "xray_flux_secondary_6hour":
        "NOAA SWPC GOES secondary xrays 6-hour "
        "product (keyless): flux/observed_flux/"
        "electron_correction by energy band as "
        "published, nulls stay null; maximum and "
        "energy list derived here, labelled "
        "derived; secondary cross-check, not "
        "primary, and a flare class is not "
        "declared here",
    "rtsw_ephemerides":
        "NOAA SWPC RTSW ephemerides 1-hour product "
        "(keyless): spacecraft source/active flag and "
        "GCI/GSE position/velocity components as "
        "published, nulls stay null; active-row count "
        "and source list derived here, labelled "
        "derived; ephemeris position is not solar-wind "
        "plasma/magnetic-field measurement",
    "tracked_satellites":
        "wheretheiss.at tracked-satellite list "
        "(keyless): name and NORAD id as published, "
        "nulls stay null; id list derived here, "
        "labelled derived; the list is what that rung "
        "tracks, not the full satellite catalog",
    "coordinates_lookup":
        "wheretheiss.at coordinates lookup (keyless): "
        "timezone id, UTC offset hours, country code "
        "and map URL for a latitude/longitude as "
        "published, nulls stay null; hemisphere "
        "derived here, labelled derived; a timezone/"
        "country lookup is not an observing forecast",
    "satellite_catalog_entry":
        "CelesTrak SATCAT catalog record by NORAD id "
        "(keyless): object name/id, type, ops status, "
        "owner, launch/decay dates and site, period, "
        "inclination, apogee/perigee and RCS as "
        "published, empty strings and non-numeric "
        "fields stay null; decayed flag derived here, "
        "labelled derived; a catalog record is not a "
        "live position or pass prediction",
    "solar_edited_events":
        "NOAA SWPC edited solar events (keyless): "
        "begin/max/end datetimes, observatory, type, "
        "frequency and particulars as published, "
        "empty strings stay null; type counts derived "
        "here, labelled derived; an edited event "
        "report is not a flare forecast",
    "small_body_query":
        "NASA/JPL SBDB query (keyless): full name, "
        "primary designation and orbit class as "
        "published for the first page, nulls stay "
        "null; class counts on the page derived here, "
        "labelled derived, and the published total "
        "count is not the page size; a catalog query "
        "page is not a close-approach forecast",
    "satellite_positions":
        "wheretheiss.at satellite positions at two "
        "timestamps an hour apart (keyless): name/id, "
        "latitude/longitude, altitude, velocity, "
        "visibility, footprint, timestamp and solar "
        "latitude/longitude as published, nulls stay "
        "null; altitude change derived here, labelled "
        "derived; two published positions are not a "
        "pass prediction",
    "satellite_catalog_group":
        "CelesTrak SATCAT catalog group (keyless, "
        "closed group allowlist): object name/id, "
        "NORAD id, type, ops status, owner, "
        "launch/decay dates as published, empty "
        "strings stay null; decayed and owner counts "
        "derived here, labelled derived; a catalog "
        "group page is not live positions",
    "stellar_hosts":
        "NASA Exoplanet Archive stellarhosts TAP "
        "(keyless): nearest host stars with system "
        "star/planet counts, effective temperature, "
        "radius, mass and distance as published, "
        "nulls stay null; distance in light years "
        "derived here, labelled derived; a host "
        "catalog page is not a planet census",
    "xray_flux_1day":
        "NOAA SWPC GOES primary X-ray flux 1-day "
        "series (keyless): time, satellite, energy "
        "band, flux, observed flux and electron "
        "correction as published, nulls stay null; "
        "maximum flux and energy list derived here, "
        "labelled derived; a flare class is not "
        "declared here and the 3-day series exceeds "
        "the sealed 1MB rung cap, not claimed",
    "nearest_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets within 10 pc: planet/host "
        "names, orbital period, radius, mass, "
        "distance and discovery year as published, "
        "nulls stay null; rows are sorted by "
        "distance here because TAP top-N ordering "
        "is not trusted, light-year distance and "
        "nearest planet derived here, labelled "
        "derived; a 10 pc page is not a planet "
        "census",
    "small_body_class":
        "NASA/JPL SBDB query by orbit class "
        "(keyless, closed class allowlist): full "
        "name, primary designation, orbit class and "
        "diameter as published, empty fields stay "
        "null; class counts on the page derived "
        "here, labelled derived, and the published "
        "total count is not the page size; a "
        "catalog class page is not a close-approach "
        "forecast",
    "temperate_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with equilibrium "
        "temperature 200-320 K and radius under "
        "2 Earth radii: planet/host names, orbital "
        "period, radius, equilibrium temperature, "
        "distance and discovery year as published, "
        "nulls stay null; rows are sorted by "
        "distance here because TAP top-N ordering "
        "is not trusted, light-year distance and "
        "nearest temperate planet derived here, "
        "labelled derived; equilibrium temperature "
        "is not habitability and a temperate page "
        "is not a planet census",
    "multiplanet_systems":
        "NASA Exoplanet Archive stellarhosts TAP "
        "(keyless) hosts with at least 6 known "
        "planets: hostname, planet count and "
        "distance as published, nulls stay null; "
        "rows are sorted by planet count here "
        "because TAP top-N ordering is not "
        "trusted, maximum planet count and "
        "light-year distance derived here, "
        "labelled derived; a known-planet count "
        "is a detection tally, not a system "
        "census",
    "small_body_group":
        "NASA/JPL SBDB query by small-body group "
        "(keyless, closed group allowlist neo/pha "
        "only, other groups rung-fail and are not "
        "claimed): full name, primary "
        "designation, orbit class and diameter "
        "as published, empty fields stay null; "
        "class counts on the page derived here, "
        "labelled derived, and the published "
        "total count is not the page size; a "
        "group catalog page is not a "
        "close-approach forecast and pha "
        "membership is not an impact prediction",
    "hot_jupiters":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with orbital period under "
        "10 days and radius at least 8 Earth radii: "
        "planet/host names, orbital period, radius, "
        "mass, distance and discovery year as "
        "published, nulls stay null; rows are sorted "
        "by orbital period here because TAP top-N "
        "ordering is not trusted, light-year distance "
        "and shortest-period planet derived here, "
        "labelled derived; the period/radius cuts are "
        "a named selection, not a physical class "
        "boundary, and a hot-jupiter page is not a "
        "planet census",
    "binary_star_hosts":
        "NASA Exoplanet Archive stellarhosts TAP "
        "(keyless) hosts in systems with at least 2 "
        "stars: hostname, star count, planet count "
        "and distance as published, nulls stay null; "
        "rows are sorted by distance here because "
        "TAP top-N ordering is not trusted, maximum "
        "star count and light-year distance derived "
        "here, labelled derived; a star count is a "
        "catalog tally, not proof the companion is "
        "bound, and a binary-host page is not a "
        "system census",
    "small_body_kind":
        "NASA/JPL SBDB query by small-body kind "
        "(keyless, closed kind allowlist a/c only, "
        "other kinds are not claimed): full name, "
        "primary designation, orbit class and "
        "diameter as published, empty fields stay "
        "null; class counts on the page derived "
        "here, labelled derived, and the published "
        "total count is not the page size; a kind "
        "catalog page is not a close-approach "
        "forecast and kind membership is not an "
        "impact prediction",
    "eccentric_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with orbital eccentricity "
        "at least 0.6: planet/host names, orbital "
        "period, eccentricity, radius, distance and "
        "discovery year as published, nulls stay "
        "null; rows are sorted by eccentricity here "
        "because TAP top-N ordering is not trusted, "
        "light-year distance and most-eccentric "
        "planet derived here, labelled derived; the "
        "0.6 cut is a named selection, not a "
        "physical class boundary, eccentricity is "
        "not an impact or stability prediction, and "
        "an eccentric page is not a planet census",
    "super_earth_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with radius 1.25 to 2 "
        "Earth radii and orbital period under 100 "
        "days: planet/host names, orbital period, "
        "radius, mass, distance and discovery year "
        "as published, nulls stay null; rows are "
        "sorted by distance here because TAP top-N "
        "ordering is not trusted, light-year "
        "distance and nearest planet derived here, "
        "labelled derived; the radius/period cuts "
        "are a named selection, not a physical class "
        "boundary, radius is not habitability, and "
        "a super-earth page is not a planet census; "
        "the unbounded pscomppars selection is "
        "oversize against the sealed 1MB rung cap, "
        "named not claimed, cap not raised",
    "imaged_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with discovery method "
        "Imaging: planet/host names, discovery "
        "method, orbital period, distance and "
        "discovery year as published, nulls stay "
        "null; rows are sorted by distance here "
        "because TAP top-N ordering is not trusted, "
        "light-year distance and nearest planet "
        "derived here, labelled derived; discovery "
        "method is a catalog label, not proof of a "
        "direct image in hand, and an imaged page "
        "is not a planet census; the unbounded "
        "pscomppars selection is oversize against "
        "the sealed 1MB rung cap, named not "
        "claimed, cap not raised",
    "microlensing_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with discovery method "
        "Microlensing: planet/host names, discovery "
        "method, orbital period, distance and "
        "discovery year as published, nulls stay "
        "null; rows are sorted by distance here "
        "because TAP top-N ordering is not "
        "trusted, light-year distance and "
        "nearest planet derived here, labelled "
        "derived; discovery method is a catalog "
        "label, microlensing is not proof of re-observation, and a "
        "microlensing page is not a planet census; "
        "the unbounded pscomppars selection is "
        "oversize against the sealed 1MB rung "
        "cap, named not claimed, cap not raised",
    "pulsar_timing_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with discovery method "
        "Pulsar Timing: planet/host names, discovery "
        "method, orbital period, distance and "
        "discovery year as published, nulls stay "
        "null; rows are sorted by distance here "
        "because TAP top-N ordering is not "
        "trusted, light-year distance and "
        "nearest planet derived here, labelled "
        "derived; discovery method is a catalog "
        "label, timing is not proof of a surface, and a "
        "pulsar timing page is not a planet census; "
        "the unbounded pscomppars selection is "
        "oversize against the sealed 1MB rung "
        "cap, named not claimed, cap not raised",
    "astrometry_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with discovery method "
        "Astrometry: planet/host names, discovery "
        "method, orbital period, distance and "
        "discovery year as published, nulls stay "
        "null; rows are sorted by distance here "
        "because TAP top-N ordering is not "
        "trusted, light-year distance and "
        "nearest planet derived here, labelled "
        "derived; discovery method is a catalog "
        "label, wobble is not proof of habitability, and a "
        "astrometry page is not a planet census; "
        "the unbounded pscomppars selection is "
        "oversize against the sealed 1MB rung "
        "cap, named not claimed, cap not raised",
    "transit_timing_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with discovery method "
        "Transit Timing Variations: planet/host "
        "names, discovery method, orbital period, "
        "distance and discovery year as published, "
        "nulls stay null; rows are sorted by "
        "distance here because TAP top-N ordering "
        "is not trusted, light-year distance and "
        "nearest planet derived here, labelled "
        "derived; discovery method is a catalog "
        "label, timing variations are not proof of "
        "habitability, and a transit timing page "
        "is not a planet census; the unbounded "
        "pscomppars selection is bounded by the "
        "sealed 1MB rung cap, cap not raised, "
        "oversize would fail named at the rung",
    "eclipse_timing_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with discovery method "
        "Eclipse Timing Variations: planet/host "
        "names, discovery method, orbital period, "
        "distance and discovery year as published, "
        "nulls stay null; rows are sorted by "
        "distance here because TAP top-N ordering "
        "is not trusted, light-year distance and "
        "nearest planet derived here, labelled "
        "derived; discovery method is a catalog "
        "label, eclipse timing is not proof of a "
        "surface, and an eclipse timing page is "
        "not a planet census; the unbounded "
        "pscomppars selection is bounded by the "
        "sealed 1MB rung cap, cap not raised, "
        "oversize would fail named at the rung",
    "orbital_brightness_planets":
        "NASA Exoplanet Archive pscomppars TAP "
        "(keyless) planets with discovery method "
        "Orbital Brightness Modulation: "
        "planet/host names, discovery method, "
        "orbital period, distance and discovery "
        "year as published, nulls stay null; rows "
        "are sorted by distance here because TAP "
        "top-N ordering is not trusted, light-year "
        "distance and nearest planet derived here, "
        "labelled derived; discovery method is a "
        "catalog label, brightness modulation is "
        "not proof of habitability, and an orbital "
        "brightness page is not a planet census; "
        "the unbounded pscomppars selection is "
        "bounded by the sealed 1MB rung cap, cap "
        "not raised, oversize would fail named at "
        "the rung",
}
_RUNGS = {
    "iss": "celestrak.org/NORAD/elements/gp.php?CATNR=25544",
    "iss_fallback": "api.wheretheiss.at/v1/satellites/25544",
    "launches": "ll.thespacedevs.com/2.2.0/launch/upcoming",
    "neo": "ssd-api.jpl.nasa.gov/cad.api",
    "solar_kp": "services.swpc.noaa.gov/products/"
                "noaa-planetary-k-index.json",
    "solar_kp_forecast": "services.swpc.noaa.gov/products/"
                         "noaa-planetary-k-index-forecast.json",
    "solar_wind": "services.swpc.noaa.gov/products/summary/"
                  "solar-wind-speed.json",
    "solar_mag": "services.swpc.noaa.gov/products/summary/"
                 "solar-wind-mag-field.json",
    "solar_alerts": "services.swpc.noaa.gov/products/alerts.json",
    "exoplanet": "exoplanetarchive.ipac.caltech.edu/TAP/sync",
    "satellite": "celestrak.org/NORAD/elements/gp.php?CATNR=<id>",
    "moon": None,
    "meteors": None,
    "launch_detail": "ll.thespacedevs.com/2.2.0/launch/<uuid>/",
    "planets": None,
    "eclipses": None,
    "stars": None,
    "constellations": None,
    "deep_sky": None,
    "sun": None,
    "seasons": None,
    "people_in_space": "ll.thespacedevs.com/2.2.0/astronaut/"
                       "?in_space=true",
    "stations": "ll.thespacedevs.com/2.2.0/spacestation/",
    "conjunctions": None,
    "observing_plan": None,
    "comets": "ssd-api.jpl.nasa.gov/cad.api?kind=c",
    "aurora": "services.swpc.noaa.gov/products/"
              "noaa-planetary-k-index-forecast.json",
    "space_weather_alerts": "services.swpc.noaa.gov/"
                            "products/alerts.json",
    "launch_windows": "ll.thespacedevs.com/2.2.0/launch/"
                      "upcoming/?mode=detailed",
    "asteroid_detail": "ssd-api.jpl.nasa.gov/sbdb.api?sstr=",
    "solar_wind_detail": "services.swpc.noaa.gov/products/"
                         "geospace/propagated-solar-wind-1-hour.json",
    "station_passes": "celestrak.org/NORAD/elements/gp.php"
                      "?CATNR=<station id>",
    "close_approach_detail": "ssd-api.jpl.nasa.gov/cad.api"
                             "?des=<designation>",
    "flare_activity": "services.swpc.noaa.gov/json/goes/"
                      "primary/xrays-1-day.json",
    "satellite_search": "celestrak.org/NORAD/elements/"
                        "gp.php?NAME=<name>",
    "proton_flux": "services.swpc.noaa.gov/json/goes/"
                   "primary/integral-protons-1-day.json",
    "solar_regions": "services.swpc.noaa.gov/json/"
                     "solar_regions.json",
    "satellite_group": "celestrak.org/NORAD/elements/"
                       "gp.php?GROUP=<group>",
    "electron_flux": "services.swpc.noaa.gov/json/goes/"
                     "primary/integral-electrons-1-day.json",
    "geomagnetic_dst": "services.swpc.noaa.gov/products/"
                       "kyoto-dst.json",
    "fireballs": "ssd-api.jpl.nasa.gov/fireball.api",
    "goes_magnetometer": "services.swpc.noaa.gov/json/goes/"
                         "primary/magnetometers-1-day.json",
    "solar_radio_flux": "services.swpc.noaa.gov/json/"
                        "f107_cm_flux.json",
    "noaa_scales": "services.swpc.noaa.gov/products/"
                   "noaa-scales.json",
    "differential_proton_flux":
        "services.swpc.noaa.gov/json/goes/primary/"
        "differential-protons-1-day.json",
    "differential_electron_flux":
        "services.swpc.noaa.gov/json/goes/primary/"
        "differential-electrons-1-day.json",
    "planetary_k_minute": "services.swpc.noaa.gov/json/"
                          "planetary_k_index_1m.json",
    "xray_flare_latest": "services.swpc.noaa.gov/json/"
                         "goes/primary/"
                         "xray-flares-latest.json",
    "solar_cycle_observed":
        "services.swpc.noaa.gov/json/solar-cycle/"
        "observed-solar-cycle-indices.json",
    "solar_cycle_predicted":
        "services.swpc.noaa.gov/json/solar-cycle/"
        "predicted-solar-cycle.json",
    "aurora_ovation": "services.swpc.noaa.gov/json/"
                      "ovation_aurora_latest.json",
    "xray_flares_7day": "services.swpc.noaa.gov/json/"
                        "goes/primary/"
                        "xray-flares-7-day.json",
    "solar_probabilities": "services.swpc.noaa.gov/json/"
                           "solar_probabilities.json",
    "xray_flare_latest_secondary":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "xray-flares-latest.json",
    "electron_flux_3day":
        "services.swpc.noaa.gov/json/goes/primary/"
        "integral-electrons-3-day.json",
    "solar_flux_10cm": "services.swpc.noaa.gov/products/"
                       "summary/10cm-flux.json",
    "proton_flux_3day":
        "services.swpc.noaa.gov/json/goes/primary/"
        "integral-protons-3-day.json",
    "boulder_k_minute": "services.swpc.noaa.gov/json/"
                        "boulder_k_index_1m.json",
    "electron_flux_secondary":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "integral-electrons-1-day.json",
    "proton_flux_secondary":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "integral-protons-1-day.json",
    "magnetometer_secondary":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "magnetometers-1-day.json",
    "xray_flux_secondary":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "xrays-1-day.json",
    "differential_electron_flux_3day":
        "services.swpc.noaa.gov/json/goes/primary/"
        "differential-electrons-3-day.json",
    "magnetometer_3day":
        "services.swpc.noaa.gov/json/goes/primary/"
        "magnetometers-3-day.json",
    "differential_proton_flux_secondary":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "differential-protons-1-day.json",
    "magnetometer_secondary_3day":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "magnetometers-3-day.json",
    "proton_flux_secondary_3day":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "integral-protons-3-day.json",
    "differential_electron_flux_secondary":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "differential-electrons-1-day.json",
    "electron_flux_secondary_3day":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "integral-electrons-3-day.json",
    "differential_electron_flux_secondary_3day":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "differential-electrons-3-day.json",
    "xray_flares_7day_secondary":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "xray-flares-7-day.json",
    "sentry_impacts":
        "ssd-api.jpl.nasa.gov/sentry.api",
    "scout_neocp":
        "ssd-api.jpl.nasa.gov/scout.api",
    "sunspot_report":
        "services.swpc.noaa.gov/json/"
        "sunspot_report.json",
    "xray_flux_6hour":
        "services.swpc.noaa.gov/json/goes/primary/"
        "xrays-6-hour.json",
    "proton_flux_6hour":
        "services.swpc.noaa.gov/json/goes/primary/"
        "integral-protons-6-hour.json",
    "magnetometer_6hour":
        "services.swpc.noaa.gov/json/goes/primary/"
        "magnetometers-6-hour.json",
    "electron_flux_6hour":
        "services.swpc.noaa.gov/json/goes/primary/"
        "integral-electrons-6-hour.json",
    "differential_electron_flux_6hour":
        "services.swpc.noaa.gov/json/goes/primary/"
        "differential-electrons-6-hour.json",
    "differential_proton_flux_6hour":
        "services.swpc.noaa.gov/json/goes/primary/"
        "differential-protons-6-hour.json",
    "electron_flux_secondary_6hour":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "integral-electrons-6-hour.json",
    "proton_flux_secondary_6hour":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "integral-protons-6-hour.json",
    "magnetometer_secondary_6hour":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "magnetometers-6-hour.json",
    "differential_electron_flux_secondary_6hour":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "differential-electrons-6-hour.json",
    "differential_proton_flux_secondary_6hour":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "differential-protons-6-hour.json",
    "xray_flux_secondary_6hour":
        "services.swpc.noaa.gov/json/goes/secondary/"
        "xrays-6-hour.json",
    "rtsw_ephemerides":
        "services.swpc.noaa.gov/json/rtsw/"
        "rtsw_ephemerides_1h.json",
    "tracked_satellites":
        "api.wheretheiss.at/v1/satellites",
    "coordinates_lookup":
        "api.wheretheiss.at/v1/coordinates/<lat>,<lon>",
    "satellite_catalog_entry":
        "celestrak.org/satcat/records.php"
        "?CATNR=<id>&FORMAT=JSON",
    "solar_edited_events":
        "services.swpc.noaa.gov/json/"
        "edited_events.json",
    "small_body_query":
        "ssd-api.jpl.nasa.gov/sbdb_query.api"
        "?fields=full_name,pdes,class&limit=<n>",
    "satellite_positions":
        "api.wheretheiss.at/v1/satellites/<id>/"
        "positions?timestamps=<t-3600>,<t>",
    "satellite_catalog_group":
        "celestrak.org/satcat/records.php"
        "?GROUP=<group>&FORMAT=JSON",
    "stellar_hosts":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=stellarhosts",
    "xray_flux_1day":
        "services.swpc.noaa.gov/json/goes/primary/"
        "xrays-1-day.json",
    "nearest_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+sy_dist<10",
    "small_body_class":
        "ssd-api.jpl.nasa.gov/sbdb_query.api"
        "?fields=full_name,pdes,class,diameter"
        "&sb-class=<class>&limit=<n>",
    "temperate_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+pl_eqt+200..320",
    "multiplanet_systems":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=stellarhosts+sy_pnum>=6",
    "small_body_group":
        "ssd-api.jpl.nasa.gov/sbdb_query.api"
        "?fields=full_name,pdes,class,diameter"
        "&sb-group=<neo|pha>&limit=<n>",
    "hot_jupiters":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+pl_orbper<10+pl_rade>=8",
    "binary_star_hosts":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=stellarhosts+sy_snum>=2",
    "small_body_kind":
        "ssd-api.jpl.nasa.gov/sbdb_query.api"
        "?fields=full_name,pdes,class,diameter"
        "&sb-kind=<a|c>&limit=<n>",
    "eccentric_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+pl_orbeccen>=0.6",
    "super_earth_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+pl_rade+1.25..2"
        "+pl_orbper<100",
    "imaged_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+discoverymethod=Imaging",
    "microlensing_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+discoverymethod=Microlensing",
    "pulsar_timing_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+discoverymethod=Pulsar+Timing",
    "astrometry_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+discoverymethod=Astrometry",
    "transit_timing_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+discoverymethod="
        "Transit+Timing+Variations",
    "eclipse_timing_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+discoverymethod="
        "Eclipse+Timing+Variations",
    "orbital_brightness_planets":
        "exoplanetarchive.ipac.caltech.edu/TAP/sync"
        "?query=pscomppars+discoverymethod="
        "Orbital+Brightness+Modulation",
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


def _point(lat: Any, lon: Any, *, required: bool) -> tuple | dict:
    if lat is None and lon is None:
        if required:
            return _bad("latitude and longitude are required")
        return (None, None)
    if lat is None or lon is None:
        return _bad("latitude and longitude must be given together")
    la = _num("latitude", lat, -90.0, 90.0)
    if isinstance(la, dict):
        return la
    lo = _num("longitude", lon, -180.0, 180.0)
    if isinstance(lo, dict):
        return lo
    return (la, lo)


def _fetch_json(url: str, timeout_s: int = 20) -> Any:
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    if parsed.scheme != "https":
        raise ValueError(f"rung scheme {parsed.scheme!r} is not https")
    if host not in ALLOWED_HOSTS:
        raise ValueError(f"host {host!r} is not a space rung")
    req = urllib.request.Request(
        url, headers={"User-Agent": "nomorals-space-observatory/1"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        final = urllib.parse.urlparse(resp.geturl())
        if final.scheme != "https" \
                or (final.hostname or "") not in ALLOWED_HOSTS:
            raise ValueError(
                f"redirect to non-rung host {final.hostname!r}")
        raw = resp.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("rung response exceeded 1MB cap")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, (dict, list)):
        raise ValueError("rung returned non-object/non-array JSON")
    return data


def _prov(action: str, now: float, evidence: str,
          rung: str | None = None, **extra: Any) -> dict[str, Any]:
    return {
        "organ": "space_observatory", "action": action,
        "source": _SOURCES[action], "retrieved_at": now,
        "retrieved_at_utc": datetime.fromtimestamp(
            now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rung": rung or _RUNGS.get(action), "evidence": evidence,
        **extra}


def _to_float(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        out = float(v)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


# ---------------------------------------------------------------- ISS

def kepler_eccentric_anomaly(mean_anomaly_rad: float,
                             eccentricity: float) -> float:
    """Solve M = E - e*sin(E) by Newton iteration (e < 0.9)."""
    m = mean_anomaly_rad % (2 * math.pi)
    e_anom = m if eccentricity < 0.8 else math.pi
    for _ in range(50):
        delta = (e_anom - eccentricity * math.sin(e_anom) - m) / (
            1 - eccentricity * math.cos(e_anom))
        e_anom -= delta
        if abs(delta) < 1e-12:
            break
    return e_anom


def _gmst_rad(dt: datetime) -> float:
    jd = dt.timestamp() / 86400.0 + 2440587.5
    hours = (18.697374558 + 24.06570982441908
             * (jd - 2451545.0)) % 24.0
    return math.radians(hours * 15.0)


def _elements_state(elements: dict, when: datetime) -> dict[str, Any]:
    """Propagation of GP mean elements to ``when``.

    Kepler two-body plus secular J2 rates (nodal regression,
    apsidal precession, mean-anomaly correction) and the
    element set's mean-motion-dot when present. Still not SGP4:
    no short-periodic terms, no drag model beyond ndot, spherical
    Earth. Live cross-check 2026-12-26 against wheretheiss.at at
    13.2h epoch age is recorded in the lane packet; the caller
    names the bound, never hides it.
    """
    epoch = datetime.fromisoformat(
        str(elements["EPOCH"]).replace("Z", "+00:00"))
    if epoch.tzinfo is None:
        epoch = epoch.replace(tzinfo=timezone.utc)
    mean_motion_rev_day = float(elements["MEAN_MOTION"])
    ecc = float(elements["ECCENTRICITY"])
    incl = math.radians(float(elements["INCLINATION"]))
    raan = math.radians(float(elements["RA_OF_ASC_NODE"]))
    argp = math.radians(float(elements["ARG_OF_PERICENTER"]))
    mean_anom0 = math.radians(float(elements["MEAN_ANOMALY"]))
    n = mean_motion_rev_day * 2 * math.pi / 86400.0  # rad/s
    semi_major = (MU_EARTH_KM3_S2 / (n * n)) ** (1.0 / 3.0)
    dt_s = (when - epoch).total_seconds()
    # Secular J2 rates: without nodal regression alone the ISS
    # node error is ~5 deg/day, which dominated the live
    # cross-check error before these terms were added.
    j2 = 1.08262668e-3
    p_km = semi_major * (1 - ecc * ecc)
    j2_factor = j2 * (EARTH_RADIUS_KM / p_km) ** 2 * n
    cos_i = math.cos(incl)
    raan += -1.5 * j2_factor * cos_i * dt_s
    argp += 0.75 * j2_factor * (5 * cos_i * cos_i - 1) * dt_s
    mean_anom_rate = n + 0.75 * j2_factor * math.sqrt(1 - ecc * ecc) \
        * (3 * cos_i * cos_i - 1)
    ndot = _to_float(elements.get("MEAN_MOTION_DOT")) or 0.0
    ndot_rad_s2 = ndot * 2 * math.pi / 86400.0 ** 2
    mean_anom = mean_anom0 + mean_anom_rate * dt_s \
        + 0.5 * ndot_rad_s2 * dt_s * dt_s
    e_anom = kepler_eccentric_anomaly(mean_anom, ecc)
    cos_e, sin_e = math.cos(e_anom), math.sin(e_anom)
    r_km = semi_major * (1 - ecc * cos_e)
    true_anom = math.atan2(math.sqrt(1 - ecc * ecc) * sin_e,
                           cos_e - ecc)
    # Perifocal -> ECI rotation R3(-raan) R1(-incl) R3(-argp).
    u = argp + true_anom
    cos_u, sin_u = math.cos(u), math.sin(u)
    cos_o, sin_o = math.cos(raan), math.sin(raan)
    cos_i, sin_i = math.cos(incl), math.sin(incl)
    x = r_km * (cos_o * cos_u - sin_o * sin_u * cos_i)
    y = r_km * (sin_o * cos_u + cos_o * sin_u * cos_i)
    z = r_km * (sin_u * sin_i)
    # ECI -> ECEF by GMST rotation about z (spherical Earth).
    gmst = _gmst_rad(when)
    cos_g, sin_g = math.cos(gmst), math.sin(gmst)
    xe = cos_g * x + sin_g * y
    ye = -sin_g * x + cos_g * y
    ze = z
    lat = math.degrees(math.asin(max(-1.0, min(1.0, ze / r_km))))
    lon = math.degrees(math.atan2(ye, xe))
    speed = math.sqrt(MU_EARTH_KM3_S2 * (2.0 / r_km
                                         - 1.0 / semi_major))
    return {
        "epoch": epoch, "semi_major_km": semi_major,
        "period_minutes": 2 * math.pi / n / 60.0,
        "ecef_km": (xe, ye, ze), "radius_km": r_km,
        "latitude": lat, "longitude": lon,
        "altitude_km": r_km - EARTH_RADIUS_KM,
        "velocity_km_s": speed,
    }


def propagate_iss(elements: dict, when: datetime) -> dict[str, Any]:
    """Public: propagated ISS subpoint at ``when`` (two-body)."""
    st = _elements_state(elements, when)
    return {"latitude": round(st["latitude"], 4),
            "longitude": round(st["longitude"], 4),
            "altitude_km": round(st["altitude_km"], 2),
            "velocity_km_s": round(st["velocity_km_s"], 3),
            "period_minutes": round(st["period_minutes"], 2),
            "epoch_utc": st["epoch"].strftime("%Y-%m-%dT%H:%M:%SZ")}


def _observer_view(state: dict, lat: float,
                   lon: float) -> dict[str, Any]:
    lat_r, lon_r = math.radians(lat), math.radians(lon)
    ox = EARTH_RADIUS_KM * math.cos(lat_r) * math.cos(lon_r)
    oy = EARTH_RADIUS_KM * math.cos(lat_r) * math.sin(lon_r)
    oz = EARTH_RADIUS_KM * math.sin(lat_r)
    dx, dy, dz = (state["ecef_km"][0] - ox,
                  state["ecef_km"][1] - oy,
                  state["ecef_km"][2] - oz)
    east = -math.sin(lon_r) * dx + math.cos(lon_r) * dy
    north = (-math.sin(lat_r) * math.cos(lon_r) * dx
             - math.sin(lat_r) * math.sin(lon_r) * dy
             + math.cos(lat_r) * dz)
    up = (math.cos(lat_r) * math.cos(lon_r) * dx
          + math.cos(lat_r) * math.sin(lon_r) * dy
          + math.sin(lat_r) * dz)
    range_km = math.sqrt(dx * dx + dy * dy + dz * dz)
    elevation = math.degrees(math.asin(
        max(-1.0, min(1.0, up / range_km))))
    azimuth = math.degrees(math.atan2(east, north)) % 360.0
    return {"range_km": round(range_km, 1),
            "azimuth_deg": round(azimuth, 2),
            "elevation_deg": round(elevation, 2),
            "above_horizon": elevation > 0}


_COMPASS = ("N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
            "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW")


def _compass(azimuth_deg: float) -> str:
    return _COMPASS[int((azimuth_deg % 360.0) / 22.5 + 0.5) % 16]


def _validate_elements(row: Any) -> dict:
    if not isinstance(row, dict):
        raise ValueError("elements rung returned no element set")
    checks = {"MEAN_MOTION": (1.0, 20.0), "ECCENTRICITY": (0.0, 0.9),
              "INCLINATION": (0.0, 180.0),
              "RA_OF_ASC_NODE": (0.0, 360.0),
              "ARG_OF_PERICENTER": (0.0, 360.0),
              "MEAN_ANOMALY": (0.0, 360.0)}
    for key, (lo, hi) in checks.items():
        value = _to_float(row.get(key))
        if value is None or not lo <= value <= hi:
            raise ValueError(
                f"elements rung field {key}={row.get(key)!r} "
                f"outside {lo}..{hi}")
    if not row.get("EPOCH"):
        raise ValueError("elements rung returned no EPOCH")
    return row


def _passes(elements: dict, lat: float, lon: float, start: datetime,
            hours: int, min_elevation: float) -> list[dict]:
    step_s = 30
    total_steps = int(hours * 3600 / step_s)
    samples = []
    for i in range(total_steps + 1):
        when = start + timedelta(seconds=i * step_s)
        view = _observer_view(_elements_state(elements, when),
                              lat, lon)
        samples.append((when, view))
    passes = []
    i = 0
    while i < len(samples) and len(passes) < MAX_PASSES:
        if samples[i][1]["elevation_deg"] < min_elevation:
            i += 1
            continue
        j = i
        while j + 1 < len(samples) and \
                samples[j + 1][1]["elevation_deg"] >= min_elevation:
            j += 1
        peak_when, peak_view = max(
            samples[i:j + 1],
            key=lambda s: s[1]["elevation_deg"])
        passes.append({
            "rise_utc": samples[i][0].strftime("%Y-%m-%dT%H:%M:%SZ"),
            "set_utc": samples[j][0].strftime("%Y-%m-%dT%H:%M:%SZ"),
            "peak_utc": peak_when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "duration_seconds": int(
                (samples[j][0] - samples[i][0]).total_seconds()),
            "max_elevation_deg": peak_view["elevation_deg"],
            "peak_azimuth_deg": peak_view["azimuth_deg"],
            "peak_direction": _compass(peak_view["azimuth_deg"]),
            "rise_azimuth_deg": samples[i][1]["azimuth_deg"],
            "rise_direction": _compass(
                samples[i][1]["azimuth_deg"]),
            "set_azimuth_deg": samples[j][1]["azimuth_deg"],
            "set_direction": _compass(samples[j][1]["azimuth_deg"]),
            "min_range_km": peak_view["range_km"],
            "truncated_at_window_start": i == 0,
            "truncated_at_window_end": j == len(samples) - 1,
        })
        i = j + 1
    return passes


def _iss(lat: float | None, lon: float | None, hours: int,
         min_elevation: float, fetch: Callable, now: float,
         evidence: str) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    try:
        data = fetch("https://celestrak.org/NORAD/elements/gp.php"
                     "?CATNR=25544&FORMAT=json")
        rows = data if isinstance(data, list) else []
        elements = _validate_elements(rows[0] if rows else None)
    except Exception as elements_exc:  # noqa: BLE001 - fallback named
        # Position-only fallback; passes are NOT derived from it.
        data = fetch("https://api.wheretheiss.at/v1/satellites/25544")
        if not isinstance(data, dict) \
                or _to_float(data.get("latitude")) is None:
            raise ValueError(
                f"elements rung failed ({elements_exc}) and "
                "position fallback returned no position") from None
        out: dict[str, Any] = {
            "ok": True, "action": "iss", "satellite": "ISS (ZARYA)",
            "norad_id": 25544, "mode": "position_fallback",
            "position": {
                "latitude": data.get("latitude"),
                "longitude": data.get("longitude"),
                "altitude_km": data.get("altitude"),
                "velocity_km_s": (
                    _to_float(data.get("velocity")) / 3600.0
                    if _to_float(data.get("velocity")) else None),
                "visibility": data.get("visibility"),
                "footprint_km": data.get("footprint"),
            },
            "passes": None,
            "passes_note": "elements rung down "
                           f"({str(elements_exc)[:160]}); pass "
                           "prediction needs orbital elements "
                           "and is not faked from a position fix",
            "provenance": _prov("iss", now, evidence,
                                rung=_RUNGS["iss_fallback"]),
        }
        if lat is not None:
            out["observer"] = {"latitude": lat, "longitude": lon}
            out["observer_note"] = (
                "observer view needs propagated elements; "
                "not computed from the fallback fix")
        return out
    state = _elements_state(elements, when)
    epoch_age_hours = (when - state["epoch"]).total_seconds() / 3600.0
    out = {
        "ok": True, "action": "iss", "satellite": "ISS (ZARYA)",
        "norad_id": 25544, "mode": "elements_propagated",
        "position": {
            "latitude": round(state["latitude"], 4),
            "longitude": round(state["longitude"], 4),
            "altitude_km": round(state["altitude_km"], 2),
            "velocity_km_s": round(state["velocity_km_s"], 3),
            "period_minutes": round(state["period_minutes"], 2),
            "inclination_deg": _to_float(elements["INCLINATION"]),
        },
        "elements_epoch_utc": state["epoch"].strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "elements_age_hours": round(epoch_age_hours, 2),
        "model_note": "Kepler propagation of GP mean elements "
                      "with secular J2 rates + mean-motion-dot "
                      "(spherical Earth, GMST rotation); not "
                      "SGP4 — no short-periodic/drag terms, "
                      "position and pass times approximate and "
                      "degrading with epoch age; not "
                      "navigation-grade",
        "provenance": _prov("iss", now, evidence),
    }
    if abs(epoch_age_hours) > 72:
        out["stale_elements_warning"] = (
            f"elements epoch is {epoch_age_hours:.1f}h from now; "
            "propagated position/pass times degrade accordingly")
    if lat is not None:
        out["observer"] = {"latitude": lat, "longitude": lon,
                           **_observer_view(state, lat, lon)}
        if abs(epoch_age_hours) > 24 * 7:
            out["passes"] = None
            out["passes_note"] = (
                "pass prediction refused: elements epoch older "
                "than 7 days, two-body error unbounded for "
                "pass timing")
        else:
            passes = _passes(elements, lat, lon, when, hours,
                             min_elevation)
            for row in passes:
                row["provenance"] = _prov("iss", now, evidence)
            out["passes"] = passes
            out["pass_window"] = {
                "hours": hours, "min_elevation_deg": min_elevation,
                "scan_step_seconds": 30,
                "count": len(passes),
                "zero_passes_named": len(passes) == 0,
                "note": "geometric elevation only; daylight/"
                        "twilight visibility not assessed",
            }
    else:
        out["passes"] = None
        out["passes_note"] = ("give latitude+longitude for "
                              "observer view and pass prediction")
    return out


# ------------------------------------------------------------- launches

def _launches(limit: int, fetch: Callable, now: float,
              evidence: str) -> dict:
    qs = urllib.parse.urlencode(
        {"limit": limit, "mode": "list", "ordering": "net"})
    data = fetch(f"https://ll.thespacedevs.com/2.2.0/launch/"
                 f"upcoming/?{qs}")
    if not isinstance(data, dict) \
            or not isinstance(data.get("results"), list):
        raise ValueError("launch rung returned no results list")
    rows = []
    for item in data["results"][:limit]:
        if not isinstance(item, dict):
            continue
        net = item.get("net")
        countdown = None
        if isinstance(net, str):
            try:
                net_dt = datetime.fromisoformat(
                    net.replace("Z", "+00:00"))
                countdown = int(net_dt.timestamp() - now)
            except ValueError:
                countdown = None
        status = item.get("status") or {}
        precision = item.get("net_precision") or {}
        rows.append({
            "name": item.get("name"),
            "net_utc": net,
            "countdown_seconds": countdown,
            "net_precision": precision.get("name")
            if isinstance(precision, dict) else None,
            "status": status.get("name")
            if isinstance(status, dict) else None,
            "provider": item.get("lsp_name"),
            "pad": item.get("pad"),
            "location": item.get("location"),
            "mission": item.get("mission"),
            "mission_type": item.get("mission_type"),
            "orbit": item.get("orbit"),
            "window_start_utc": item.get("window_start"),
            "window_end_utc": item.get("window_end"),
            "provenance": _prov("launches", now, evidence),
        })
    return {"ok": True, "action": "launches", "count": len(rows),
            "total_upcoming": data.get("count"),
            "zero_results_named": len(rows) == 0,
            "launches": rows,
            "provenance": _prov("launches", now, evidence)}


# ------------------------------------------------------------------ neo

def _diameter_estimate_km(h_mag: float | None) -> dict | None:
    if h_mag is None:
        return None
    # D = 1329/sqrt(albedo) * 10^(-H/5); bracket albedo 0.25..0.05.
    hi = 1329.0 / math.sqrt(0.05) * 10 ** (-h_mag / 5.0)
    lo = 1329.0 / math.sqrt(0.25) * 10 ** (-h_mag / 5.0)
    return {"min_km": round(lo, 4), "max_km": round(hi, 4),
            "basis": "H magnitude, albedo bracket 0.25..0.05; "
                     "estimate, not a measurement"}


def _neo(days: int, limit: int, max_dist_au: float, sort: str,
         fetch: Callable, now: float, evidence: str) -> dict:
    start = datetime.fromtimestamp(now, timezone.utc).date()
    end = start + timedelta(days=days)
    qs = urllib.parse.urlencode({
        "date-min": str(start), "date-max": str(end),
        "dist-max": max_dist_au,
        "sort": "date" if sort == "date" else "dist",
        "limit": limit})
    data = fetch(f"https://ssd-api.jpl.nasa.gov/cad.api?{qs}")
    if not isinstance(data, dict):
        raise ValueError("NEO rung returned non-object JSON")
    fields = data.get("fields") or []
    rows = []
    for raw in data.get("data") or []:
        if not isinstance(raw, list) or len(raw) != len(fields):
            continue
        rec = dict(zip(fields, raw))
        dist_au = _to_float(rec.get("dist"))
        rows.append({
            "designation": rec.get("des"),
            "close_approach_utc": rec.get("cd"),
            "distance_au": dist_au,
            "distance_km": (round(dist_au * AU_KM)
                            if dist_au is not None else None),
            "distance_lunar": (round(dist_au * AU_KM / LUNAR_KM, 2)
                               if dist_au is not None else None),
            "distance_min_au": _to_float(rec.get("dist_min")),
            "distance_max_au": _to_float(rec.get("dist_max")),
            "relative_velocity_km_s": _to_float(rec.get("v_rel")),
            "absolute_magnitude_h": _to_float(rec.get("h")),
            "diameter_estimate": _diameter_estimate_km(
                _to_float(rec.get("h"))),
            "provenance": _prov("neo", now, evidence),
        })
    rows = rows[:limit]
    closest = min(
        (r for r in rows if r["distance_au"] is not None),
        key=lambda r: r["distance_au"], default=None)
    return {"ok": True, "action": "neo",
            "window": {"start": str(start), "end": str(end),
                       "days": days, "max_dist_au": max_dist_au},
            "sort": sort, "count": len(rows),
            "total_in_window": _to_float(data.get("total")),
            "zero_results_named": len(rows) == 0,
            "closest": closest, "approaches": rows,
            "provenance": _prov("neo", now, evidence)}


# ---------------------------------------------------------------- solar

def _g_scale(kp: float | None) -> str | None:
    if kp is None:
        return None
    if kp < 5:
        return "G0 (quiet to active)"
    return f"G{min(5, int(kp) - 4)} storm"


def _aurora_heuristic(kp: float | None) -> str | None:
    if kp is None:
        return None
    if kp >= 7:
        return ("Kp>=7: aurora plausibly visible at mid "
                "latitudes (heuristic, not a forecast)")
    if kp >= 5:
        return ("Kp 5-6: aurora plausibly visible at high "
                "latitudes, possible further south (heuristic)")
    if kp >= 3:
        return ("Kp 3-4: aurora mainly polar/high-latitude "
                "(heuristic)")
    return "Kp<3: aurora confined near the poles (heuristic)"


def _solar(fetch: Callable, now: float, evidence: str) -> dict:
    out: dict[str, Any] = {"ok": True, "action": "solar",
                           "rungs_failed": {}}

    def grab(key: str, url: str) -> Any:
        try:
            return fetch(url)
        except Exception as exc:  # noqa: BLE001 - named partial
            out["rungs_failed"][key] = str(exc)[:300]
            return None

    kp_rows = grab("kp", "https://services.swpc.noaa.gov/products/"
                         "noaa-planetary-k-index.json")
    if isinstance(kp_rows, list) and kp_rows:
        parsed = [{"time_tag_utc": r.get("time_tag"),
                   "kp": _to_float(r.get("Kp"))}
                  for r in kp_rows if isinstance(r, dict)]
        parsed = [r for r in parsed if r["kp"] is not None]
        if parsed:
            latest = parsed[-1]
            out["kp"] = {
                "latest": latest,
                "max_recent": max(parsed, key=lambda r: r["kp"]),
                "recent": parsed[-8:],
                "g_scale": _g_scale(latest["kp"]),
                "aurora_heuristic": _aurora_heuristic(latest["kp"]),
                "provenance": _prov("solar", now, evidence,
                                    rung=_RUNGS["solar_kp"]),
            }
    forecast = grab("kp_forecast",
                    "https://services.swpc.noaa.gov/products/"
                    "noaa-planetary-k-index-forecast.json")
    if isinstance(forecast, list) and forecast:
        upcoming = []
        for r in forecast:
            if not isinstance(r, dict):
                continue
            if str(r.get("observed", "")).lower() == "observed":
                continue
            kp = _to_float(r.get("kp"))
            if kp is None:
                continue
            upcoming.append({"time_tag_utc": r.get("time_tag"),
                             "kp": kp,
                             "kind": r.get("observed"),
                             "noaa_scale": r.get("noaa_scale")})
        if upcoming:
            out["kp_forecast"] = {
                "next": upcoming[:8],
                "max_forecast_kp": max(r["kp"] for r in upcoming),
                "provenance": _prov(
                    "solar", now, evidence,
                    rung=_RUNGS["solar_kp_forecast"]),
            }
    wind = grab("solar_wind",
                "https://services.swpc.noaa.gov/products/summary/"
                "solar-wind-speed.json")
    if isinstance(wind, list) and wind and isinstance(wind[0], dict):
        speed = _to_float(wind[0].get("proton_speed"))
        if speed is not None:
            out["solar_wind"] = {
                "proton_speed_km_s": speed,
                "time_tag_utc": wind[0].get("time_tag"),
                "regime": ("fast stream" if speed >= 600 else
                           "elevated" if speed >= 500 else
                           "typical slow wind"),
                "provenance": _prov("solar", now, evidence,
                                    rung=_RUNGS["solar_wind"]),
            }
    mag = grab("imf", "https://services.swpc.noaa.gov/products/"
                      "summary/solar-wind-mag-field.json")
    if isinstance(mag, list) and mag and isinstance(mag[0], dict):
        bz = _to_float(mag[0].get("bz_gsm"))
        if bz is not None or _to_float(mag[0].get("bt")) is not None:
            out["imf"] = {
                "bt_nt": _to_float(mag[0].get("bt")),
                "bz_gsm_nt": bz,
                "bz_note": ("southward Bz couples solar wind into "
                            "the magnetosphere (storm-favourable)"
                            if bz is not None and bz < 0 else
                            "northward/neutral Bz (less coupling)"),
                "time_tag_utc": mag[0].get("time_tag"),
                "provenance": _prov("solar", now, evidence,
                                    rung=_RUNGS["solar_mag"]),
            }
    alerts = grab("alerts", "https://services.swpc.noaa.gov/"
                            "products/alerts.json")
    if isinstance(alerts, list) and alerts:
        rows = []
        for r in alerts[:3]:
            if not isinstance(r, dict):
                continue
            message = str(r.get("message") or "")
            headline = next(
                (ln.strip() for ln in message.splitlines()
                 if ln.strip() and "Space Weather Message Code"
                 not in ln and "Serial Number" not in ln
                 and "Issue Time" not in ln), "")
            rows.append({
                "product_id": r.get("product_id"),
                "issue_datetime_utc": r.get("issue_datetime"),
                "headline": headline[:240],
                "provenance": _prov("solar", now, evidence,
                                    rung=_RUNGS["solar_alerts"]),
            })
        if rows:
            out["alerts"] = rows
    if not any(k in out for k in
               ("kp", "kp_forecast", "solar_wind", "imf", "alerts")):
        raise ValueError(
            "all SWPC sub-rungs failed: "
            + "; ".join(f"{k}: {v}" for k, v
                        in out["rungs_failed"].items()))
    out["provenance"] = _prov("solar", now, evidence,
                              rung=_RUNGS["solar_kp"])
    return out


# ------------------------------------------------------------ exoplanet

_EXO_QUERY_RE = re.compile(r"^[A-Za-z0-9 .\-+']+$")


def _exoplanet(query: str, limit: int, fetch: Callable, now: float,
               evidence: str) -> dict:
    columns = ("pl_name,hostname,disc_year,discoverymethod,"
               "pl_orbper,pl_rade,pl_bmasse,sy_dist")
    if query:
        if not _EXO_QUERY_RE.match(query):
            return _bad("exoplanet query may contain only letters, "
                        "digits, space, '.', '-', '+', apostrophe "
                        "(ADQL injection guard)")
        escaped = query.replace("'", "''")
        adql = (f"select top {limit} {columns} from pscomppars "
                f"where hostname like '%{escaped}%' "
                f"or pl_name like '%{escaped}%' "
                "order by disc_year desc")
        mode = "search"
    else:
        adql = (f"select top {limit} {columns} from pscomppars "
                "order by disc_year desc, pl_name")
        mode = "recent_discoveries"
    qs = urllib.parse.urlencode({"query": adql, "format": "json"})
    data = fetch("https://exoplanetarchive.ipac.caltech.edu/TAP/"
                 f"sync?{qs}")
    if not isinstance(data, list):
        raise ValueError("exoplanet rung returned non-array JSON")
    rows = []
    for rec in data[:limit]:
        if not isinstance(rec, dict):
            continue
        dist_pc = _to_float(rec.get("sy_dist"))
        rows.append({
            "planet": rec.get("pl_name"),
            "host_star": rec.get("hostname"),
            "discovery_year": rec.get("disc_year"),
            "discovery_method": rec.get("discoverymethod"),
            "orbital_period_days": _to_float(rec.get("pl_orbper")),
            "radius_earth_radii": _to_float(rec.get("pl_rade")),
            "mass_earth_masses": _to_float(rec.get("pl_bmasse")),
            "distance_pc": dist_pc,
            "distance_ly": (round(dist_pc * PC_LY, 2)
                            if dist_pc is not None else None),
            "provenance": _prov("exoplanet", now, evidence),
        })
    return {"ok": True, "action": "exoplanet", "mode": mode,
            "query": query or None, "count": len(rows),
            "zero_results_named": len(rows) == 0,
            "planets": rows,
            "note": "pscomppars composite parameters; null fields "
                    "are unmeasured, never filled in",
            "provenance": _prov("exoplanet", now, evidence)}


# ------------------------------------------------------------ satellite

def _orbital_regime(period_minutes: float, eccentricity: float,
                    mean_altitude_km: float) -> str:
    if eccentricity >= 0.25:
        return "HEO (highly elliptical)"
    if 1400.0 <= period_minutes <= 1470.0:
        return "GEO belt (near-geosynchronous period)"
    if mean_altitude_km < 2000.0:
        return "LEO"
    if mean_altitude_km < 35786.0:
        return "MEO"
    return "above GEO"


def _satellite(norad_id: int, alias: str | None,
               lat: float | None, lon: float | None, hours: int,
               min_elevation: float, fetch: Callable, now: float,
               evidence: str) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    data = fetch("https://celestrak.org/NORAD/elements/gp.php"
                 f"?CATNR={norad_id}&FORMAT=json")
    rows = data if isinstance(data, list) else []
    if not rows:
        raise ValueError(
            f"elements rung returned no element set for NORAD "
            f"{norad_id} (unknown or decayed object); position "
            "is not invented")
    elements = _validate_elements(rows[0])
    returned_id = elements.get("NORAD_CAT_ID")
    if returned_id is not None and int(returned_id) != norad_id:
        raise ValueError(
            f"elements rung returned NORAD {returned_id} for "
            f"requested {norad_id}; refusing mismatched object")
    state = _elements_state(elements, when)
    epoch_age_hours = (when - state["epoch"]).total_seconds() / 3600.0
    ecc = float(elements["ECCENTRICITY"])
    semi_major = state["semi_major_km"]
    out: dict[str, Any] = {
        "ok": True, "action": "satellite",
        "satellite": elements.get("OBJECT_NAME"),
        "object_id": elements.get("OBJECT_ID"),
        "norad_id": norad_id, "alias": alias,
        "mode": "elements_propagated",
        "position": {
            "latitude": round(state["latitude"], 4),
            "longitude": round(state["longitude"], 4),
            "altitude_km": round(state["altitude_km"], 2),
            "velocity_km_s": round(state["velocity_km_s"], 3),
            "period_minutes": round(state["period_minutes"], 2),
            "inclination_deg": _to_float(elements["INCLINATION"]),
            "eccentricity": ecc,
            "perigee_altitude_km": round(
                semi_major * (1 - ecc) - EARTH_RADIUS_KM, 2),
            "apogee_altitude_km": round(
                semi_major * (1 + ecc) - EARTH_RADIUS_KM, 2),
            "orbital_regime": _orbital_regime(
                state["period_minutes"], ecc,
                semi_major - EARTH_RADIUS_KM),
        },
        "elements_epoch_utc": state["epoch"].strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "elements_age_hours": round(epoch_age_hours, 2),
        "classification_type": elements.get("CLASSIFICATION_TYPE"),
        "element_set_no": elements.get("ELEMENT_SET_NO"),
        "model_note": "Kepler propagation of GP mean elements "
                      "with secular J2 rates + mean-motion-dot "
                      "(spherical Earth, GMST rotation); not "
                      "SGP4 — no short-periodic/drag terms, "
                      "position and pass times approximate and "
                      "degrading with epoch age; not "
                      "navigation-grade; no position-only "
                      "fallback exists for arbitrary NORAD ids",
        "provenance": _prov(
            "satellite", now, evidence,
            rung=f"celestrak.org/NORAD/elements/gp.php"
                 f"?CATNR={norad_id}"),
    }
    if abs(epoch_age_hours) > 72:
        out["stale_elements_warning"] = (
            f"elements epoch is {epoch_age_hours:.1f}h from now; "
            "propagated position/pass times degrade accordingly")
    if lat is not None:
        out["observer"] = {"latitude": lat, "longitude": lon,
                           **_observer_view(state, lat, lon)}
        if abs(epoch_age_hours) > 24 * 7:
            out["passes"] = None
            out["passes_note"] = (
                "pass prediction refused: elements epoch older "
                "than 7 days, two-body error unbounded for "
                "pass timing")
        else:
            passes = _passes(elements, lat, lon, when, hours,
                             min_elevation)
            for row in passes:
                row["provenance"] = out["provenance"]
            out["passes"] = passes
            out["pass_window"] = {
                "hours": hours, "min_elevation_deg": min_elevation,
                "scan_step_seconds": 30,
                "count": len(passes),
                "zero_passes_named": len(passes) == 0,
                "note": "geometric elevation only; daylight/"
                        "twilight visibility not assessed",
            }
    else:
        out["passes"] = None
        out["passes_note"] = ("give latitude+longitude for "
                              "observer view and pass prediction")
    return out


# ----------------------------------------------------------------- moon

_SYNODIC_DAYS = 29.530588853
# Known new moon 2000-01-06 18:14 UTC; phase-age arithmetic from
# this epoch is approximate (true lunation length varies by
# hours), which the output names.
_NEW_MOON_EPOCH = datetime(2000, 1, 6, 18, 14,
                           tzinfo=timezone.utc)
_PHASE_NAMES = ("New Moon", "Waxing Crescent", "First Quarter",
                "Waxing Gibbous", "Full Moon", "Waning Gibbous",
                "Last Quarter", "Waning Crescent")
_QUARTER_NAMES = ("New Moon", "First Quarter", "Full Moon",
                  "Last Quarter")


def moon_state(when: datetime) -> dict[str, Any]:
    """Low-precision lunar state (truncated Meeus series).

    Longitude/latitude/distance from the largest periodic terms
    only: position good to roughly a degree, distance to a few
    thousand km, illumination to about a percent. Named as such
    in every output row; never ephemeris-grade.
    """
    jd = when.timestamp() / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    mean_lon = (218.3164477 + 481267.88123421 * t) % 360.0
    elongation = math.radians(
        (297.8501921 + 445267.1114034 * t) % 360.0)
    sun_anom = math.radians(
        (357.5291092 + 35900.0502909 * t) % 360.0)
    moon_anom = math.radians(
        (134.9633964 + 477198.8675055 * t) % 360.0)
    arg_lat = math.radians(
        (93.2720950 + 483202.0175233 * t) % 360.0)
    lon = mean_lon \
        + 6.289 * math.sin(moon_anom) \
        + 1.274 * math.sin(2 * elongation - moon_anom) \
        + 0.658 * math.sin(2 * elongation) \
        + 0.214 * math.sin(2 * moon_anom) \
        - 0.186 * math.sin(sun_anom) \
        - 0.114 * math.sin(2 * arg_lat)
    lat = 5.128 * math.sin(arg_lat) \
        + 0.281 * math.sin(moon_anom + arg_lat) \
        + 0.278 * math.sin(moon_anom - arg_lat) \
        + 0.173 * math.sin(2 * elongation - arg_lat)
    distance_km = 385000.56 \
        - 20905.0 * math.cos(moon_anom) \
        - 3699.0 * math.cos(2 * elongation - moon_anom) \
        - 2956.0 * math.cos(2 * elongation) \
        - 570.0 * math.cos(2 * moon_anom)
    phase_angle = 180.0 - math.degrees(elongation) \
        - 6.289 * math.sin(moon_anom) \
        + 2.100 * math.sin(sun_anom) \
        - 1.274 * math.sin(2 * elongation - moon_anom) \
        - 0.658 * math.sin(2 * elongation) \
        - 0.214 * math.sin(2 * moon_anom) \
        - 0.110 * math.sin(arg_lat)
    illumination = (1.0 + math.cos(math.radians(phase_angle))) / 2.0
    age_days = ((when - _NEW_MOON_EPOCH).total_seconds()
                / 86400.0) % _SYNODIC_DAYS
    # Phase fraction from mean elongation (tracks the actual
    # lunation); age_days is mean-synodic arithmetic and can
    # drift hours from the true age, as the model note names.
    fraction = (math.degrees(elongation) % 360.0) / 360.0
    phase_index = int((fraction * 8) + 0.5) % 8
    # Ecliptic -> equatorial (mean obliquity, truncated).
    obliquity = math.radians(23.4392911 - 0.0000004
                             * (jd - 2451545.0))
    lon_r, lat_r = math.radians(lon % 360.0), math.radians(lat)
    ra = math.atan2(
        math.sin(lon_r) * math.cos(obliquity)
        - math.tan(lat_r) * math.sin(obliquity),
        math.cos(lon_r)) % (2 * math.pi)
    dec = math.asin(
        math.sin(lat_r) * math.cos(obliquity)
        + math.cos(lat_r) * math.sin(obliquity) * math.sin(lon_r))
    return {
        "phase_name": _PHASE_NAMES[phase_index],
        "illumination_fraction": round(illumination, 4),
        "illumination_percent": round(illumination * 100.0, 1),
        "age_days": round(age_days, 2),
        "synodic_fraction": round(fraction, 4),
        "waxing": fraction < 0.5,
        "distance_km": round(distance_km),
        "distance_lunar": round(distance_km / LUNAR_KM, 3),
        "angular_diameter_arcmin": round(
            math.degrees(2 * math.atan(1737.4 / distance_km))
            * 60.0, 1),
        "ecliptic_longitude_deg": round(lon % 360.0, 2),
        "ecliptic_latitude_deg": round(lat, 2),
        "right_ascension_hours": round(
            math.degrees(ra) / 15.0, 3),
        "declination_deg": round(math.degrees(dec), 2),
        "_ra_rad": ra, "_dec_rad": dec,
    }


def _next_phase_events(when: datetime,
                       count: int = 4) -> list[dict]:
    age_days = ((when - _NEW_MOON_EPOCH).total_seconds()
                / 86400.0)
    events = []
    quarter = _SYNODIC_DAYS / 4.0
    index = math.floor(age_days / quarter) + 1
    for step in range(count):
        k = index + step
        event_time = _NEW_MOON_EPOCH + timedelta(
            days=k * quarter)
        events.append({
            "phase": _QUARTER_NAMES[k % 4],
            "at_utc_approx": event_time.strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "in_days": round(
                (event_time - when).total_seconds() / 86400.0, 2),
        })
    return events


def _alt_az(ra_rad: float, dec_rad: float, when: datetime,
            lat: float, lon: float) -> dict[str, Any]:
    hour_angle = _gmst_rad(when) + math.radians(lon) - ra_rad
    lat_r = math.radians(lat)
    altitude = math.asin(
        math.sin(dec_rad) * math.sin(lat_r)
        + math.cos(dec_rad) * math.cos(lat_r)
        * math.cos(hour_angle))
    azimuth = math.atan2(
        -math.cos(dec_rad) * math.sin(hour_angle),
        math.sin(dec_rad) * math.cos(lat_r)
        - math.cos(dec_rad) * math.sin(lat_r)
        * math.cos(hour_angle)) % (2 * math.pi)
    azimuth_deg = math.degrees(azimuth)
    return {"azimuth_deg": round(azimuth_deg, 2),
            "direction": _compass(azimuth_deg),
            "elevation_deg": round(math.degrees(altitude), 2),
            "above_horizon": altitude > 0}


def _moon(lat: float | None, lon: float | None, now: float) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    state = moon_state(when)
    ra_rad, dec_rad = state.pop("_ra_rad"), state.pop("_dec_rad")
    out: dict[str, Any] = {
        "ok": True, "action": "moon",
        "at_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        **state,
        "next_phase_events": _next_phase_events(when),
        "model_note": "truncated Meeus low-precision series + "
                      "mean-synodic phase age from the "
                      "2000-01-06 new moon; position ~degree, "
                      "distance ~thousands of km, quarter "
                      "times approximate to hours; not "
                      "ephemeris-grade, no network rung",
        "provenance": _prov("moon", now, "local_computed",
                            rung=None, network="none claimed"),
    }
    if lat is not None:
        out["observer"] = {
            "latitude": lat, "longitude": lon,
            **_alt_az(ra_rad, dec_rad, when, lat, lon)}
    return out


# -------------------------------------------------------------- meteors

# (name, peak (m, d), activity start, activity end, typical ZHR
# or None when outburst-variable, entry velocity km/s, radiant
# RA hours, radiant Dec deg, parent body). Typical-year values in
# the IMO major-shower style; peak dates shift by about a day
# year to year and ZHR is a zenithal ideal, both named in output.
_SHOWERS = (
    ("Quadrantids", (1, 3), (12, 28), (1, 12), 110, 41,
     15.33, 49.0, "2003 EH1 (asteroid)"),
    ("Lyrids", (4, 22), (4, 14), (4, 30), 18, 49,
     18.07, 34.0, "C/1861 G1 (Thatcher)"),
    ("Eta Aquariids", (5, 6), (4, 19), (5, 28), 50, 66,
     22.53, -1.0, "1P/Halley"),
    ("Southern Delta Aquariids", (7, 30), (7, 12), (8, 23), 25,
     41, 22.67, -16.0, "96P/Machholz (probable)"),
    ("Perseids", (8, 13), (7, 17), (8, 24), 100, 59,
     3.07, 58.0, "109P/Swift-Tuttle"),
    ("Draconids", (10, 8), (10, 6), (10, 10), None, 20,
     17.47, 54.0, "21P/Giacobini-Zinner"),
    ("Orionids", (10, 21), (10, 2), (11, 7), 20, 66,
     6.33, 16.0, "1P/Halley"),
    ("Southern Taurids", (11, 5), (9, 10), (11, 20), 5, 27,
     3.87, 13.0, "2P/Encke"),
    ("Northern Taurids", (11, 12), (10, 20), (12, 10), 5, 29,
     3.87, 22.0, "2P/Encke"),
    ("Leonids", (11, 17), (11, 6), (11, 30), 15, 71,
     10.13, 22.0, "55P/Tempel-Tuttle"),
    ("Geminids", (12, 14), (12, 4), (12, 20), 150, 35,
     7.47, 33.0, "3200 Phaethon (asteroid)"),
    ("Ursids", (12, 22), (12, 17), (12, 26), 10, 33,
     14.47, 76.0, "8P/Tuttle"),
)


def _meteors(days: int, limit: int, lat: float | None,
             lon: float | None, now: float) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    rows = []
    for (name, peak, start, end, zhr, velocity, ra_h, dec_deg,
         parent) in _SHOWERS:
        for year in (when.year - 1, when.year, when.year + 1):
            peak_dt = datetime(year, peak[0], peak[1], 12,
                               tzinfo=timezone.utc)
            start_year = year - 1 if start[0] > peak[0] else year
            end_year = year + 1 if end[0] < peak[0] else year
            start_dt = datetime(start_year, start[0], start[1],
                                tzinfo=timezone.utc)
            end_dt = datetime(end_year, end[0], end[1], 23, 59,
                              tzinfo=timezone.utc)
            active = start_dt <= when <= end_dt
            days_to_peak = (peak_dt.date() - when.date()).days
            if not active and not 0 <= days_to_peak <= days:
                continue
            peak_moon = moon_state(peak_dt)
            illum = peak_moon["illumination_percent"]
            row: dict[str, Any] = {
                "shower": name,
                "status": "active" if active else "upcoming",
                "peak_date_approx": str(peak_dt.date()),
                "days_to_peak": days_to_peak,
                "activity_window": {
                    "start": str(start_dt.date()),
                    "end": str(end_dt.date())},
                "typical_zhr": zhr,
                "zhr_note": ("outburst-variable; no single "
                             "typical ZHR claimed"
                             if zhr is None else
                             "zenithal hourly rate under ideal "
                             "dark skies, radiant at zenith; "
                             "observed rates are lower"),
                "entry_velocity_km_s": velocity,
                "radiant": {"right_ascension_hours": ra_h,
                            "declination_deg": dec_deg},
                "parent_body": parent,
                "moon_at_peak": {
                    "phase_name": peak_moon["phase_name"],
                    "illumination_percent": illum,
                    "interference": (
                        "bright moon near peak will wash out "
                        "faint meteors" if illum >= 70 else
                        "moderate moonlight at peak"
                        if illum >= 40 else
                        "dark skies near peak (moonlight low)"),
                },
                "provenance": _prov(
                    "meteors", now, "local_computed", rung=None,
                    network="none claimed"),
            }
            if lat is not None:
                row["radiant_now"] = {
                    "latitude": lat, "longitude": lon,
                    **_alt_az(math.radians(ra_h * 15.0),
                              math.radians(dec_deg), when,
                              lat, lon)}
            rows.append(row)
    rows.sort(key=lambda r: r["peak_date_approx"])
    total = len(rows)
    rows = rows[:limit]
    return {
        "ok": True, "action": "meteors",
        "window_days": days, "count": len(rows),
        "total_in_window": total,
        "more_in_window_named": total > len(rows),
        "zero_results_named": total == 0,
        "active_now": [r["shower"] for r in rows
                       if r["status"] == "active"],
        "showers": rows,
        "model_note": "curated typical-year major-shower "
                      "calendar computed locally; peak dates "
                      "shift ~1 day year to year, activity "
                      "windows and ZHR are typical values, "
                      "not a forecast for a specific night",
        "provenance": _prov("meteors", now, "local_computed",
                            rung=None, network="none claimed"),
    }


# --------------------------------------------------------- launch_detail

_LAUNCH_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
MAX_DESCRIPTION_CHARS = 1000
MAX_URLS = 5


def _nested(obj: Any, *keys: str) -> Any:
    cur = obj
    for key in keys:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


def _url_rows(value: Any) -> dict[str, Any]:
    urls = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and item.get("url"):
                urls.append({"url": item["url"],
                             "title": item.get("title")})
            elif isinstance(item, str):
                urls.append({"url": item, "title": None})
    return {"count": len(urls), "urls": urls[:MAX_URLS],
            "more_named": len(urls) > MAX_URLS}


def _launch_detail(launch_id: str, fetch: Callable, now: float,
                   evidence: str) -> dict:
    data = fetch("https://ll.thespacedevs.com/2.2.0/launch/"
                 f"{launch_id}/?mode=detailed")
    if not isinstance(data, dict) or not data.get("name"):
        raise ValueError("launch detail rung returned no launch")
    returned_id = data.get("id")
    if returned_id is not None \
            and str(returned_id).lower() != launch_id.lower():
        raise ValueError(
            f"launch detail rung returned id {returned_id} for "
            f"requested {launch_id}; refusing mismatched launch")
    net = data.get("net")
    countdown = None
    if isinstance(net, str):
        try:
            countdown = int(datetime.fromisoformat(
                net.replace("Z", "+00:00")).timestamp() - now)
        except ValueError:
            countdown = None
    description = _nested(data, "mission", "description")
    description_out = None
    if isinstance(description, str):
        description_out = {
            "text": description[:MAX_DESCRIPTION_CHARS],
            "full_chars": len(description),
            "truncated_named":
                len(description) > MAX_DESCRIPTION_CHARS,
        }
    return {
        "ok": True, "action": "launch_detail",
        "id": returned_id or launch_id,
        "name": data.get("name"),
        "net_utc": net, "countdown_seconds": countdown,
        "net_precision": _nested(data, "net_precision", "name"),
        "status": _nested(data, "status", "name"),
        "status_description": _nested(data, "status",
                                      "description"),
        "window_start_utc": data.get("window_start"),
        "window_end_utc": data.get("window_end"),
        "probability_percent": _to_float(data.get("probability")),
        "weather_concerns": data.get("weather_concerns"),
        "hold_reason": data.get("holdreason"),
        "fail_reason": data.get("failreason"),
        "in_hold": data.get("inhold"),
        "tbd_time": data.get("tbdtime"),
        "tbd_date": data.get("tbddate"),
        "provider": {
            "name": _nested(data, "launch_service_provider",
                            "name"),
            "type": _nested(data, "launch_service_provider",
                            "type"),
        },
        "rocket": {
            "configuration": _nested(data, "rocket",
                                     "configuration", "name"),
            "full_name": _nested(data, "rocket", "configuration",
                                 "full_name"),
            "variant": _nested(data, "rocket", "configuration",
                               "variant"),
            "family": _nested(data, "rocket", "configuration",
                              "family"),
            "manufacturer": _nested(
                data, "rocket", "configuration", "manufacturer",
                "name"),
        },
        "mission": {
            "name": _nested(data, "mission", "name"),
            "type": _nested(data, "mission", "type"),
            "orbit": _nested(data, "mission", "orbit", "name"),
            "orbit_abbrev": _nested(data, "mission", "orbit",
                                    "abbrev"),
            "description": description_out,
        },
        "pad": {
            "name": _nested(data, "pad", "name"),
            "latitude": _to_float(_nested(data, "pad",
                                          "latitude")),
            "longitude": _to_float(_nested(data, "pad",
                                           "longitude")),
            "location": _nested(data, "pad", "location", "name"),
            "country_code": _nested(data, "pad", "location",
                                    "country_code"),
        },
        "webcast_urls": _url_rows(data.get("vidURLs")),
        "info_urls": _url_rows(data.get("infoURLs")),
        "note": "null fields are unpublished by the rung, "
                "never filled in",
        "provenance": _prov(
            "launch_detail", now, evidence,
            rung=f"ll.thespacedevs.com/2.2.0/launch/"
                 f"{launch_id}/"),
    }


# -------------------------------------------------------------- planets

# JPL approximate Keplerian elements (Standish, "Keplerian
# Elements for Approximate Positions of the Major Planets",
# Table 1: a [AU], e, I [deg], L [deg], longitude of perihelion
# [deg], longitude of ascending node [deg], referred to the mean
# ecliptic/equinox of J2000, plus rates per Julian century; the
# Earth row is the Earth-Moon barycentre) and Table 2 additional
# mean-longitude terms (b, c, s, f) for Jupiter-Neptune. The
# element set is nominally valid 1800-2050. This is an
# approximate ephemeris: no light-time, aberration, nutation or
# topocentric parallax correction, and the barycentre stands in
# for Earth. Positions are good to roughly arcminutes for the
# inner planets and up to a substantial fraction of a degree for
# the outer ones near the ends of the validity range — named in
# every output, never ephemeris-grade.
_PLANET_ELEMENTS = {
    "Mercury": ((0.38709927, 0.20563593, 7.00497902,
                 252.25032350, 77.45779628, 48.33076593),
                (0.00000037, 0.00001906, -0.00594749,
                 149472.67411175, 0.16047689, -0.12534081),
                None, 2439.7, "terrestrial"),
    "Venus": ((0.72333566, 0.00677672, 3.39467605,
               181.97909950, 131.60246718, 76.67984255),
              (0.00000390, -0.00004107, -0.00078890,
               58517.81538729, 0.00268329, -0.27769418),
              None, 6051.8, "terrestrial"),
    "Earth": ((1.00000261, 0.01671123, -0.00001531,
               100.46457166, 102.93768193, 0.0),
              (0.00000562, -0.00004392, -0.01294668,
               35999.37244981, 0.32327364, 0.0),
              None, 6371.0, "terrestrial (reference)"),
    "Mars": ((1.52371034, 0.09339410, 1.84969142,
              -4.55343205, -23.94362959, 49.55953891),
             (0.00001847, 0.00007882, -0.00813131,
              19140.30268499, 0.44441088, -0.29257343),
             None, 3389.5, "terrestrial"),
    "Jupiter": ((5.20288700, 0.04838624, 1.30439695,
                 34.39644051, 14.72847983, 100.47390909),
                (-0.00011607, -0.00013253, -0.00183714,
                 3034.74612775, 0.21252668, 0.20469106),
                (-0.00012452, 0.06064060, -0.35635438,
                 38.35125000),
                69911.0, "gas giant"),
    "Saturn": ((9.53667594, 0.05386179, 2.48599187,
                49.95424423, 92.59887831, 113.66242448),
               (-0.00125060, -0.00050991, 0.00193609,
                1222.49362201, -0.41897216, -0.28867794),
               (0.00025899, -0.13434469, 0.87320147,
                38.35125000),
               58232.0, "gas giant"),
    "Uranus": ((19.18916464, 0.04725744, 0.77263783,
                313.23810451, 170.95427630, 74.01692503),
               (-0.00196176, -0.00004397, -0.00242939,
                428.48202785, 0.40805281, 0.04240589),
               (-0.00058331, -0.97731848, 0.17689245,
                7.67025000),
               25362.0, "ice giant"),
    "Neptune": ((30.06992276, 0.00859048, 1.77004347,
                 -55.12002969, 44.96476227, 131.78422574),
                (0.00026291, 0.00005105, 0.00035372,
                 218.45945325, -0.32241464, -0.00508664),
                (-0.00041348, 0.68346318, -0.10162547,
                 7.67025000),
                24622.0, "ice giant"),
}
PLANET_NAMES = tuple(n for n in _PLANET_ELEMENTS if n != "Earth")
_ZODIAC = ("Aries", "Taurus", "Gemini", "Cancer", "Leo", "Virgo",
           "Libra", "Scorpius", "Sagittarius", "Capricornus",
           "Aquarius", "Pisces")


def _heliocentric_ecliptic_au(name: str,
                              when: datetime) -> tuple:
    """Heliocentric ecliptic J2000 xyz [AU] from Kepler elements."""
    base, rates, correction, _radius, _kind = \
        _PLANET_ELEMENTS[name]
    jd = when.timestamp() / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    a, e, incl, mean_lon, peri_lon, node_lon = (
        b + r * t for b, r in zip(base, rates))
    if correction is not None:
        b_c, c_c, s_c, f_c = correction
        mean_lon += b_c * t * t \
            + c_c * math.cos(math.radians(f_c * t)) \
            + s_c * math.sin(math.radians(f_c * t))
    arg_peri = math.radians(peri_lon - node_lon)
    mean_anom = math.radians(mean_lon - peri_lon)
    e_anom = kepler_eccentric_anomaly(mean_anom, e)
    xp = a * (math.cos(e_anom) - e)
    yp = a * math.sqrt(1 - e * e) * math.sin(e_anom)
    cw, sw = math.cos(arg_peri), math.sin(arg_peri)
    node = math.radians(node_lon)
    co, so = math.cos(node), math.sin(node)
    incl_r = math.radians(incl)
    ci, si = math.cos(incl_r), math.sin(incl_r)
    x = (cw * co - sw * so * ci) * xp \
        + (-sw * co - cw * so * ci) * yp
    y = (cw * so + sw * co * ci) * xp \
        + (-sw * so + cw * co * ci) * yp
    z = (sw * si) * xp + (cw * si) * yp
    return (x, y, z)


def _ecliptic_to_ra_dec(lon_deg: float, lat_deg: float,
                        when: datetime) -> tuple:
    jd = when.timestamp() / 86400.0 + 2440587.5
    obliquity = math.radians(23.4392911 - 0.0000004
                             * (jd - 2451545.0))
    lon_r, lat_r = math.radians(lon_deg), math.radians(lat_deg)
    ra = math.atan2(
        math.sin(lon_r) * math.cos(obliquity)
        - math.tan(lat_r) * math.sin(obliquity),
        math.cos(lon_r)) % (2 * math.pi)
    dec = math.asin(max(-1.0, min(1.0,
        math.sin(lat_r) * math.cos(obliquity)
        + math.cos(lat_r) * math.sin(obliquity)
        * math.sin(lon_r))))
    return ra, dec


def _sun_state(when: datetime) -> dict[str, Any]:
    """Geocentric Sun from the Earth-barycentre elements."""
    ex, ey, ez = _heliocentric_ecliptic_au("Earth", when)
    gx, gy, gz = -ex, -ey, -ez
    dist_au = math.sqrt(gx * gx + gy * gy + gz * gz)
    lon = math.degrees(math.atan2(gy, gx)) % 360.0
    lat = math.degrees(math.asin(gz / dist_au))
    ra, dec = _ecliptic_to_ra_dec(lon, lat, when)
    return {"ecliptic_longitude_deg": lon,
            "ecliptic_latitude_deg": lat,
            "distance_au": dist_au,
            "angular_diameter_arcmin": math.degrees(
                2 * math.atan(696000.0 / (dist_au * AU_KM))) * 60.0,
            "_ra_rad": ra, "_dec_rad": dec}


def _darkness(sun_elevation_deg: float) -> str:
    if sun_elevation_deg > 0:
        return "daylight (Sun above horizon)"
    if sun_elevation_deg > -6:
        return "civil twilight"
    if sun_elevation_deg > -12:
        return "nautical twilight"
    if sun_elevation_deg > -18:
        return "astronomical twilight"
    return "astronomical night"


def planet_state(name: str, when: datetime) -> dict[str, Any]:
    """Geocentric approximate state of one planet at ``when``."""
    canonical = name.strip().title()
    if canonical not in PLANET_NAMES:
        raise ValueError(
            f"unknown planet {name!r}; known: "
            f"{list(PLANET_NAMES)} (Earth is the reference "
            "frame, not a row)")
    px, py, pz = _heliocentric_ecliptic_au(canonical, when)
    ex, ey, ez = _heliocentric_ecliptic_au("Earth", when)
    gx, gy, gz = px - ex, py - ey, pz - ez
    dist_au = math.sqrt(gx * gx + gy * gy + gz * gz)
    helio_au = math.sqrt(px * px + py * py + pz * pz)
    lon = math.degrees(math.atan2(gy, gx)) % 360.0
    lat = math.degrees(math.asin(gz / dist_au))
    ra, dec = _ecliptic_to_ra_dec(lon, lat, when)
    sun = _sun_state(when)
    # Elongation: Sun-planet angle as seen from Earth.
    sx, sy, sz = -ex, -ey, -ez
    sun_dist = math.sqrt(sx * sx + sy * sy + sz * sz)
    cos_elong = (gx * sx + gy * sy + gz * sz) \
        / (dist_au * sun_dist)
    elongation = math.degrees(math.acos(
        max(-1.0, min(1.0, cos_elong))))
    lon_diff = (lon - sun["ecliptic_longitude_deg"] + 180.0) \
        % 360.0 - 180.0
    # Phase angle at the planet (Sun-planet-Earth).
    cos_phase = ((helio_au ** 2 + dist_au ** 2 - sun_dist ** 2)
                 / (2 * helio_au * dist_au))
    phase_angle = math.degrees(math.acos(
        max(-1.0, min(1.0, cos_phase))))
    _base, _rates, _corr, radius_km, kind = \
        _PLANET_ELEMENTS[canonical]
    semi_major = _base[0]
    if elongation < 10:
        visibility = "lost in solar glare (elongation <10 deg)"
    elif elongation < 20:
        visibility = "difficult: close to the Sun in twilight"
    elif lon_diff > 0:
        visibility = ("evening object (east of the Sun); "
                      "darkness/horizon decide tonight")
    else:
        visibility = ("morning object (west of the Sun); "
                      "darkness/horizon decide tonight")
    return {
        "planet": canonical, "kind": kind,
        "right_ascension_hours": round(math.degrees(ra) / 15.0, 3),
        "declination_deg": round(math.degrees(dec), 2),
        "ecliptic_longitude_deg": round(lon, 2),
        "ecliptic_latitude_deg": round(lat, 2),
        "tropical_zodiac_sign": _ZODIAC[int(lon // 30) % 12],
        "distance_au": round(dist_au, 4),
        "distance_km": round(dist_au * AU_KM),
        "light_time_minutes": round(dist_au * AU_KM / 299792.458
                                    / 60.0, 2),
        "heliocentric_distance_au": round(helio_au, 4),
        "elongation_deg": round(elongation, 2),
        "elongation_side": ("east (evening)" if lon_diff > 0
                            else "west (morning)"),
        "phase_angle_deg": round(phase_angle, 2),
        "illuminated_fraction": round(
            (1 + math.cos(math.radians(phase_angle))) / 2.0, 4),
        "angular_diameter_arcsec": round(math.degrees(
            2 * math.atan(radius_km / (dist_au * AU_KM)))
            * 3600.0, 2),
        "orbital_period_years_approx": round(
            semi_major ** 1.5, 3),
        "visibility_class": visibility,
        "_ra_rad": ra, "_dec_rad": dec,
    }


def _planets(query: str, limit: int, lat: float | None,
             lon: float | None, now: float) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    if query:
        name = query.strip().title()
        if name not in PLANET_NAMES:
            return _bad(
                f"unknown planet {query!r}; known planets: "
                f"{list(PLANET_NAMES)} — refusing to invent a "
                "body (Earth is the reference frame)")
        names = [name]
    else:
        names = list(PLANET_NAMES)
    sun = _sun_state(when)
    rows = []
    for name in names:
        row = planet_state(name, when)
        ra_rad, dec_rad = row.pop("_ra_rad"), row.pop("_dec_rad")
        if lat is not None:
            view = _alt_az(ra_rad, dec_rad, when, lat, lon)
            sun_view = _alt_az(sun["_ra_rad"], sun["_dec_rad"],
                               when, lat, lon)
            row["observer"] = {"latitude": lat, "longitude": lon,
                               **view}
            row["sun_elevation_deg"] = \
                sun_view["elevation_deg"]
            row["darkness"] = _darkness(sun_view["elevation_deg"])
            row["visible_now_assessment"] = (
                "above horizon in darkness/twilight; local "
                "weather and horizon obstruction not assessed"
                if view["above_horizon"]
                and sun_view["elevation_deg"] < -6
                and row["elongation_deg"] >= 10 else
                "not currently well placed (horizon, daylight/"
                "twilight, or solar glare — see fields)")
        row["provenance"] = _prov(
            "planets", now, "local_computed", rung=None,
            network="none claimed")
        rows.append(row)
    total = len(rows)
    rows = rows[:limit]
    return {
        "ok": True, "action": "planets",
        "at_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "query": query or None, "count": len(rows),
        "total": total, "more_named": total > len(rows),
        "sun_ecliptic_longitude_deg": round(
            sun["ecliptic_longitude_deg"], 2),
        "planets": rows,
        "model_note": "JPL approximate Keplerian elements "
                      "(Table 1 + Table 2 outer-planet terms, "
                      "valid 1800-2050) propagated locally; "
                      "Earth-Moon barycentre as Earth; no "
                      "light-time/aberration/nutation/"
                      "topocentric parallax; inner planets "
                      "roughly arcminute-class, outer planets "
                      "up to a substantial fraction of a "
                      "degree; zodiac sign is tropical, not "
                      "the IAU constellation; not "
                      "ephemeris-grade, no network rung",
        "provenance": _prov("planets", now, "local_computed",
                            rung=None, network="none claimed"),
    }


# ------------------------------------------------------------- eclipses

# Eclipse candidates from first principles, honestly tiered: scan
# true syzygies (Moon-Sun ecliptic elongation crossing 0 = new,
# 180 = full) on the truncated-Meeus moon series + Keplerian Sun,
# then read the Moon's ecliptic latitude at syzygy — its distance
# from a node is what permits an eclipse. This reproduces the
# known 2024-2028 eclipse dates in tests, but it is NOT a catalog:
# type is a latitude tier, timing is the syzygy instant of an
# approximate series (hours-class error, and greatest eclipse is
# not the syzygy instant anyway), gamma/path/magnitude are not
# computed, and marginal candidates may not occur at all.
MAX_ECLIPSE_LAT_DEG = 1.40


def _moon_ecliptic(when: datetime) -> tuple:
    """(lon_deg, lat_deg, distance_km) truncated-Meeus series."""
    jd = when.timestamp() / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    mean_lon = (218.3164477 + 481267.88123421 * t) % 360.0
    elong = math.radians(
        (297.8501921 + 445267.1114034 * t) % 360.0)
    sun_anom = math.radians(
        (357.5291092 + 35900.0502909 * t) % 360.0)
    moon_anom = math.radians(
        (134.9633964 + 477198.8675055 * t) % 360.0)
    arg_lat = math.radians(
        (93.2720950 + 483202.0175233 * t) % 360.0)
    lon = mean_lon \
        + 6.289 * math.sin(moon_anom) \
        + 1.274 * math.sin(2 * elong - moon_anom) \
        + 0.658 * math.sin(2 * elong) \
        + 0.214 * math.sin(2 * moon_anom) \
        - 0.186 * math.sin(sun_anom) \
        - 0.114 * math.sin(2 * arg_lat)
    lat = 5.128 * math.sin(arg_lat) \
        + 0.281 * math.sin(moon_anom + arg_lat) \
        + 0.278 * math.sin(moon_anom - arg_lat) \
        + 0.173 * math.sin(2 * elong - arg_lat)
    distance_km = 385000.56 \
        - 20905.0 * math.cos(moon_anom) \
        - 3699.0 * math.cos(2 * elong - moon_anom) \
        - 2956.0 * math.cos(2 * elong) \
        - 570.0 * math.cos(2 * moon_anom)
    return lon % 360.0, lat, distance_km


def _syzygies(start: datetime, days: int) -> list:
    """Refined (when, kind) syzygy instants in the window."""
    def elongation(when: datetime) -> float:
        moon_lon, _lat, _dist = _moon_ecliptic(when)
        sun_lon = _sun_state(when)["ecliptic_longitude_deg"]
        return (moon_lon - sun_lon) % 360.0

    step = timedelta(hours=6)
    end = start + timedelta(days=days)
    out = []
    when = start
    unwrapped = elongation(when)
    prev_when, prev_unwrapped = when, unwrapped
    while when < end:
        when = min(when + step, end)
        angle = elongation(when)
        delta = (angle - unwrapped) % 360.0
        if delta > 180.0:
            delta -= 360.0
        unwrapped += delta
        for target, kind in ((0.0, "solar"), (180.0, "lunar")):
            k = math.floor((prev_unwrapped - target) / 360.0) + 1
            threshold = k * 360.0 + target
            if prev_unwrapped < threshold <= unwrapped:
                lo, hi = prev_when, when
                lo_unwrapped = prev_unwrapped
                for _ in range(40):
                    mid = lo + (hi - lo) / 2
                    mid_angle = elongation(mid)
                    while mid_angle < lo_unwrapped - 180.0:
                        mid_angle += 360.0
                    while mid_angle > lo_unwrapped + 180.0:
                        mid_angle -= 360.0
                    if mid_angle < threshold:
                        lo, lo_unwrapped = mid, mid_angle
                    else:
                        hi = mid
                out.append((lo + (hi - lo) / 2, kind))
        prev_when, prev_unwrapped = when, unwrapped
    return out


def _eclipse_tier(kind: str, abs_lat: float,
                  moon_ang_arcmin: float,
                  sun_ang_arcmin: float) -> tuple:
    if kind == "solar":
        if abs_lat <= 0.55:
            central = ("total" if moon_ang_arcmin
                       >= sun_ang_arcmin else "annular")
            return (f"central ({central}-or-hybrid) possible",
                    "high: Moon close to a node at new moon")
        if abs_lat <= 1.15:
            return ("partial-or-central possible",
                    "likely: within node-proximity limits")
        return ("marginal partial possible near the poles",
                "marginal: may not occur; model latitude "
                "error decides")
    if abs_lat <= 0.45:
        return ("total-or-partial possible",
                "high: Moon close to a node at full moon")
    if abs_lat <= 0.95:
        return ("partial-or-total possible",
                "likely: within node-proximity limits")
    return ("penumbral-or-partial possible",
            "marginal-to-likely: penumbral at minimum if "
            "the model latitude holds")


def _eclipses(kind_filter: str, days: int, limit: int,
              lat: float | None, lon: float | None,
              now: float) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    rows = []
    syzygy_count = 0
    for syzygy_when, kind in _syzygies(when, days):
        syzygy_count += 1
        if kind_filter and kind != kind_filter:
            continue
        moon_lon, moon_lat, moon_dist = _moon_ecliptic(
            syzygy_when)
        if abs(moon_lat) > MAX_ECLIPSE_LAT_DEG:
            continue
        sun = _sun_state(syzygy_when)
        moon_ang = math.degrees(
            2 * math.atan(1737.4 / moon_dist)) * 60.0
        tier, likelihood = _eclipse_tier(
            kind, abs(moon_lat), moon_ang,
            sun["angular_diameter_arcmin"])
        # Angular distance from the nearest node along the
        # lunar orbit (inclination ~5.14 deg).
        node_distance = math.degrees(math.asin(min(
            1.0, abs(math.sin(math.radians(moon_lat)))
            / math.sin(math.radians(5.14)))))
        row: dict[str, Any] = {
            "kind": kind,
            "candidate_type_approx": tier,
            "likelihood": likelihood,
            "syzygy_utc_approx": syzygy_when.strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "days_from_now": round(
                (syzygy_when - when).total_seconds()
                / 86400.0, 2),
            "moon_ecliptic_latitude_deg": round(moon_lat, 2),
            "node_distance_deg_approx": round(node_distance, 2),
            "moon_distance_km": round(moon_dist),
            "moon_angular_diameter_arcmin": round(moon_ang, 1),
            "sun_angular_diameter_arcmin": round(
                sun["angular_diameter_arcmin"], 1),
            "provenance": _prov(
                "eclipses", now, "local_computed", rung=None,
                network="none claimed"),
        }
        if lat is not None:
            moon_ra, moon_dec = _ecliptic_to_ra_dec(
                moon_lon, moon_lat, syzygy_when)
            body_ra, body_dec = (
                (sun["_ra_rad"], sun["_dec_rad"])
                if kind == "solar" else (moon_ra, moon_dec))
            row["observer_at_syzygy"] = {
                "latitude": lat, "longitude": lon,
                "body": "sun" if kind == "solar" else "moon",
                **_alt_az(body_ra, body_dec, syzygy_when,
                          lat, lon),
                "note": "geometric altitude at the approximate "
                        "syzygy instant only; local "
                        "circumstances/path not computed",
            }
        rows.append(row)
    total = len(rows)
    rows = rows[:limit]
    return {
        "ok": True, "action": "eclipses",
        "window_days": days, "kind_filter": kind_filter or None,
        "syzygies_scanned": syzygy_count,
        "count": len(rows), "total_candidates": total,
        "more_named": total > len(rows),
        "zero_results_named": total == 0,
        "eclipses": rows,
        "model_note": "candidates computed locally by scanning "
                      "true syzygies and lunar node proximity "
                      "(truncated-Meeus moon + Keplerian sun); "
                      "NOT an eclipse catalog: type is a "
                      "latitude tier, timing is the approximate "
                      "syzygy instant (hours-class error; "
                      "greatest eclipse differs), gamma/path/"
                      "magnitude/local circumstances not "
                      "computed, marginal candidates may not "
                      "occur; never use for eclipse-trip "
                      "planning without a catalog",
        "provenance": _prov("eclipses", now, "local_computed",
                            rung=None, network="none claimed"),
    }


# ---------------------------------------------------------------- stars

# Bright-star catalog: (name, constellation, RA hours J2000,
# Dec deg J2000, visual magnitude, spectral type, distance ly
# approx, variable flag). Distances/magnitudes are the commonly
# published approximate values (several supergiant distances are
# uncertain by tens of percent — named in output); coordinates
# are precessed approximately from J2000 to date, refraction and
# proper motion not modelled.
_BRIGHT_STARS = (
    ("Sirius", "Canis Major", 6.7522, -16.7161, -1.46,
     "A1V", 8.6, False),
    ("Canopus", "Carina", 6.3992, -52.6957, -0.74,
     "A9II", 310, False),
    ("Arcturus", "Boötes", 14.2610, 19.1824, -0.05,
     "K1.5III", 36.7, False),
    ("Vega", "Lyra", 18.6156, 38.7837, 0.03, "A0Va", 25, False),
    ("Capella", "Auriga", 5.2782, 45.9980, 0.08,
     "G3III", 42.9, False),
    ("Rigel", "Orion", 5.2423, -8.2016, 0.13,
     "B8Ia", 860, False),
    ("Procyon", "Canis Minor", 7.6550, 5.2250, 0.34,
     "F5IV-V", 11.5, False),
    ("Betelgeuse", "Orion", 5.9194, 7.4070, 0.42,
     "M1-M2Ia-Iab", 550, True),
    ("Achernar", "Eridanus", 1.6286, -57.2368, 0.46,
     "B6Vep", 139, False),
    ("Hadar", "Centaurus", 14.0637, -60.3730, 0.61,
     "B1III", 390, False),
    ("Altair", "Aquila", 19.8464, 8.8683, 0.76,
     "A7V", 16.7, False),
    ("Aldebaran", "Taurus", 4.5987, 16.5093, 0.86,
     "K5III", 65.3, True),
    ("Antares", "Scorpius", 16.4901, -26.4320, 0.96,
     "M1.5Iab", 550, True),
    ("Spica", "Virgo", 13.4199, -11.1613, 0.97,
     "B1III-IV", 250, False),
    ("Pollux", "Gemini", 7.7553, 28.0262, 1.14,
     "K0III", 33.8, False),
    ("Fomalhaut", "Piscis Austrinus", 22.9608, -29.6222, 1.16,
     "A3V", 25.1, False),
    ("Deneb", "Cygnus", 20.6905, 45.2803, 1.25,
     "A2Ia", 2615, False),
    ("Regulus", "Leo", 10.1395, 11.9672, 1.35,
     "B8IVn", 79.3, False),
    ("Castor", "Gemini", 7.5766, 31.8883, 1.58,
     "A1V", 51.6, False),
    ("Bellatrix", "Orion", 5.4189, 6.3497, 1.64,
     "B2III", 250, False),
    ("Alnilam", "Orion", 5.6036, -1.2019, 1.69,
     "B0Ia", 2000, False),
    ("Alnair", "Grus", 22.1372, -46.9610, 1.74,
     "B6V", 101, False),
    ("Alioth", "Ursa Major", 12.9005, 55.9598, 1.77,
     "A1III-IV", 82.6, False),
    ("Dubhe", "Ursa Major", 11.0621, 61.7510, 1.79,
     "K0III", 123, False),
    ("Mirfak", "Perseus", 3.4054, 49.8612, 1.80,
     "F5Ib", 510, False),
    ("Wezen", "Canis Major", 7.1399, -26.3932, 1.84,
     "F8Ia", 1600, False),
    ("Kaus Australis", "Sagittarius", 18.4029, -34.3846, 1.85,
     "B9.5III", 143, False),
    ("Avior", "Carina", 8.3752, -59.5095, 1.86,
     "K3III", 610, False),
    ("Sargas", "Scorpius", 17.6219, -42.9978, 1.86,
     "F1II", 300, False),
    ("Alkaid", "Ursa Major", 13.7923, 49.3133, 1.86,
     "B3V", 103.9, False),
    ("Alnitak", "Orion", 5.6793, -1.9426, 1.88,
     "O9.7Ib", 1260, False),
    ("Menkalinan", "Auriga", 5.9921, 44.9474, 1.90,
     "A2IV", 81, False),
    ("Atria", "Triangulum Australe", 16.8111, -69.0277, 1.91,
     "K2IIb", 391, False),
    ("Alhena", "Gemini", 6.6285, 16.3993, 1.92,
     "A1IV", 109, False),
    ("Polaris", "Ursa Minor", 2.5303, 89.2641, 1.98,
     "F7Ib", 447, True),
    ("Alphard", "Hydra", 9.4598, -8.6586, 1.98,
     "K3III", 177, False),
    ("Hamal", "Aries", 2.1196, 23.4624, 2.00,
     "K2III", 65.8, False),
    ("Nunki", "Sagittarius", 18.9211, -26.2967, 2.02,
     "B2.5V", 228, False),
    ("Diphda", "Cetus", 0.7265, -17.9866, 2.04,
     "K0III", 96.3, False),
    ("Mirach", "Andromeda", 1.1622, 35.6206, 2.05,
     "M0III", 197, False),
)
BRIGHT_STAR_NAMES = tuple(row[0] for row in _BRIGHT_STARS)


def _precess_j2000(ra_rad: float, dec_rad: float,
                   when: datetime) -> tuple:
    """Approximate general precession J2000 -> date (Meeus)."""
    jd = when.timestamp() / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    arcsec = math.radians(1.0 / 3600.0)
    zeta = (2306.2181 * t + 0.30188 * t * t
            + 0.017998 * t ** 3) * arcsec
    z_angle = (2306.2181 * t + 1.09468 * t * t
               + 0.018203 * t ** 3) * arcsec
    theta = (2004.3109 * t - 0.42665 * t * t
             - 0.041833 * t ** 3) * arcsec
    a = math.cos(dec_rad) * math.sin(ra_rad + zeta)
    b = (math.cos(theta) * math.cos(dec_rad)
         * math.cos(ra_rad + zeta)
         - math.sin(theta) * math.sin(dec_rad))
    c = (math.sin(theta) * math.cos(dec_rad)
         * math.cos(ra_rad + zeta)
         + math.cos(theta) * math.sin(dec_rad))
    return (math.atan2(a, b) + z_angle) % (2 * math.pi), \
        math.asin(max(-1.0, min(1.0, c)))


def _stars(query: str, limit: int, lat: float | None,
           lon: float | None, now: float) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    needle = query.strip().lower()
    matched = [row for row in _BRIGHT_STARS
               if not needle
               or needle in row[0].lower()
               or needle in row[1].lower()]
    matched.sort(key=lambda row: row[4])
    sun = _sun_state(when)
    rows = []
    for (name, constellation, ra_h, dec_deg, magnitude,
         spectral, distance_ly, variable) in matched:
        ra_rad, dec_rad = _precess_j2000(
            math.radians(ra_h * 15.0), math.radians(dec_deg),
            when)
        row: dict[str, Any] = {
            "star": name, "constellation": constellation,
            "visual_magnitude": magnitude,
            "magnitude_note": ("variable star; catalog value "
                               "is a typical/mean magnitude"
                               if variable else None),
            "spectral_type": spectral,
            "distance_ly_approx": distance_ly,
            "right_ascension_hours_j2000": ra_h,
            "declination_deg_j2000": dec_deg,
            "right_ascension_hours_date": round(
                math.degrees(ra_rad) / 15.0, 3),
            "declination_deg_date": round(
                math.degrees(dec_rad), 2),
            "provenance": _prov(
                "stars", now, "local_computed", rung=None,
                network="none claimed"),
        }
        if lat is not None:
            view = _alt_az(ra_rad, dec_rad, when, lat, lon)
            sun_view = _alt_az(sun["_ra_rad"], sun["_dec_rad"],
                               when, lat, lon)
            row["observer"] = {"latitude": lat,
                               "longitude": lon, **view}
            row["sun_elevation_deg"] = \
                sun_view["elevation_deg"]
            row["darkness"] = _darkness(
                sun_view["elevation_deg"])
            row["visible_now_assessment"] = (
                "above horizon in darkness/twilight; light "
                "pollution/weather not assessed"
                if view["above_horizon"]
                and sun_view["elevation_deg"] < -6 else
                "not currently well placed (horizon or "
                "daylight/twilight — see fields)")
        rows.append(row)
    total = len(rows)
    rows = rows[:limit]
    return {
        "ok": True, "action": "stars",
        "at_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "query": query or None,
        "catalog_size": len(_BRIGHT_STARS),
        "count": len(rows), "total_matched": total,
        "more_named": total > len(rows),
        "zero_results_named": total == 0,
        "zero_note": ("no catalog star or constellation "
                      "matches; catalog is the 40 brightest "
                      "stars only, absence is not evidence "
                      "the star does not exist"
                      if total == 0 else None),
        "stars": rows,
        "model_note": "local 40-brightest-star catalog; J2000 "
                      "coordinates precessed approximately to "
                      "date (no nutation/refraction/proper "
                      "motion); magnitudes/distances are "
                      "published approximate values, supergiant "
                      "distances uncertain by tens of percent; "
                      "no network rung",
        "provenance": _prov("stars", now, "local_computed",
                            rung=None, network="none claimed"),
    }



# -------------------------------------------------------- constellations

# Curated major-constellation catalog: (name, IAU abbreviation,
# centre RA hours J2000, centre Dec deg J2000, area sq deg
# approx, brightest star). Centres are representative points for
# alt-az/visibility, NOT IAU boundaries; a constellation spans
# many degrees around its centre, named in output. 36 of the 88
# IAU constellations (the large/recognisable ones); absence from
# this catalog is named, never evidence a constellation is not
# real.
_CONSTELLATIONS = (
    ("Andromeda", "And", 0.80, 37.0, 722, "Alpheratz"),
    ("Aquarius", "Aqr", 22.30, -11.0, 980, "Sadalsuud"),
    ("Aquila", "Aql", 19.66, 3.0, 652, "Altair"),
    ("Aries", "Ari", 2.63, 20.0, 441, "Hamal"),
    ("Auriga", "Aur", 6.07, 42.0, 657, "Capella"),
    ("Boötes", "Boo", 14.71, 31.0, 907, "Arcturus"),
    ("Cancer", "Cnc", 8.65, 20.0, 506, "Al Tarf"),
    ("Canis Major", "CMa", 6.85, -22.0, 380, "Sirius"),
    ("Capricornus", "Cap", 21.03, -20.0, 414, "Deneb Algedi"),
    ("Carina", "Car", 8.72, -63.0, 494, "Canopus"),
    ("Cassiopeia", "Cas", 1.32, 62.0, 598, "Schedar"),
    ("Centaurus", "Cen", 13.07, -47.0, 1060, "Rigil Kentaurus"),
    ("Cetus", "Cet", 1.67, -7.0, 1231, "Diphda"),
    ("Corona Borealis", "CrB", 15.80, 33.0, 179, "Alphecca"),
    ("Crux", "Cru", 12.45, -60.0, 68, "Acrux"),
    ("Cygnus", "Cyg", 20.62, 44.0, 804, "Deneb"),
    ("Eridanus", "Eri", 3.26, -29.0, 1138, "Achernar"),
    ("Gemini", "Gem", 7.07, 22.0, 514, "Pollux"),
    ("Grus", "Gru", 22.46, -47.0, 366, "Alnair"),
    ("Hercules", "Her", 17.39, 27.0, 1225, "Kornephoros"),
    ("Hydra", "Hya", 10.12, -14.0, 1303, "Alphard"),
    ("Leo", "Leo", 10.66, 13.0, 947, "Regulus"),
    ("Libra", "Lib", 15.20, -15.0, 538, "Zubeneschamali"),
    ("Lyra", "Lyr", 18.85, 37.0, 286, "Vega"),
    ("Ophiuchus", "Oph", 17.38, -8.0, 948, "Rasalhague"),
    ("Orion", "Ori", 5.58, 6.0, 594, "Rigel"),
    ("Pegasus", "Peg", 23.08, 20.0, 1121, "Enif"),
    ("Perseus", "Per", 3.17, 45.0, 615, "Mirfak"),
    ("Phoenix", "Phe", 0.90, -49.0, 469, "Ankaa"),
    ("Pisces", "Psc", 0.47, 13.0, 889, "Alpherg"),
    ("Puppis", "Pup", 7.50, -32.0, 673, "Naos"),
    ("Sagittarius", "Sgr", 19.10, -28.0, 867,
     "Kaus Australis"),
    ("Scorpius", "Sco", 16.89, -30.0, 497, "Antares"),
    ("Taurus", "Tau", 4.70, 15.0, 797, "Aldebaran"),
    ("Triangulum Australe", "TrA", 15.89, -65.0, 110, "Atria"),
    ("Ursa Major", "UMa", 11.31, 51.0, 1280, "Alioth"),
    ("Ursa Minor", "UMi", 15.35, 78.0, 256, "Polaris"),
    ("Vela", "Vel", 9.57, -47.0, 500, "Suhail"),
    ("Virgo", "Vir", 13.40, -4.0, 1294, "Spica"),
)
CONSTELLATION_NAMES = tuple(row[0] for row in _CONSTELLATIONS)
_MONTHS = ("January", "February", "March", "April", "May",
           "June", "July", "August", "September", "October",
           "November", "December")


def _best_evening_month(ra_hours: float) -> str:
    """Month the centre transits near midnight (approx).

    Sun RA is 0h at the March equinox (~Mar 20, day 79) and
    advances ~24h/year; midnight transit needs Sun RA =
    centre RA - 12h.
    """
    sun_ra = (ra_hours - 12.0) % 24.0
    day = (79.0 + sun_ra / 24.0 * 365.25) % 365.25
    month = min(11, int(day // 30.44))
    return _MONTHS[month]


def _constellations(query: str, limit: int, lat: float | None,
                    lon: float | None, now: float) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    needle = query.strip().lower()
    matched = [row for row in _CONSTELLATIONS
               if not needle
               or needle in row[0].lower()
               or needle == row[1].lower()
               or needle in row[5].lower()]
    sun = _sun_state_of_date(when)
    rows = []
    for (name, abbr, ra_h, dec_deg, area,
         brightest) in matched:
        ra_rad, dec_rad = _precess_j2000(
            math.radians(ra_h * 15.0), math.radians(dec_deg),
            when)
        row: dict[str, Any] = {
            "constellation": name, "iau_abbreviation": abbr,
            "centre_ra_hours_j2000": ra_h,
            "centre_dec_deg_j2000": dec_deg,
            "centre_ra_hours_date": round(
                math.degrees(ra_rad) / 15.0, 3),
            "centre_dec_deg_date": round(
                math.degrees(dec_rad), 2),
            "area_sq_deg_approx": area,
            "brightest_star": brightest,
            "hemisphere": ("northern" if dec_deg > 15 else
                           "southern" if dec_deg < -15 else
                           "equatorial"),
            "best_evening_month_approx":
                _best_evening_month(ra_h),
            "provenance": _prov(
                "constellations", now, "local_computed",
                rung=None, network="none claimed"),
        }
        if lat is not None:
            view = _alt_az(ra_rad, dec_rad, when, lat, lon)
            sun_view = _alt_az(sun["_ra_rad"], sun["_dec_rad"],
                               when, lat, lon)
            # Centre circumpolar / never-rises for this latitude.
            if lat >= 0:
                circumpolar = dec_deg > 90.0 - lat
                never = dec_deg < lat - 90.0
            else:
                circumpolar = dec_deg < -90.0 - lat
                never = dec_deg > 90.0 + lat
            row["observer"] = {"latitude": lat,
                               "longitude": lon, **view}
            row["centre_circumpolar"] = bool(circumpolar)
            row["centre_never_rises"] = bool(never)
            row["sun_elevation_deg"] = \
                sun_view["elevation_deg"]
            row["darkness"] = _darkness(
                sun_view["elevation_deg"])
            row["visible_now_assessment"] = (
                "centre above horizon in darkness/twilight; "
                "the figure spans many degrees around the "
                "centre, light pollution/weather not assessed"
                if view["above_horizon"]
                and sun_view["elevation_deg"] < -6 else
                "centre not currently well placed (horizon or "
                "daylight/twilight — see fields); parts of a "
                "large figure may still be up")
        rows.append(row)
    if lat is not None:
        # Best-placed first for an observer.
        rows.sort(key=lambda r: -r["observer"]
                  ["elevation_deg"])
    total = len(rows)
    rows = rows[:limit]
    return {
        "ok": True, "action": "constellations",
        "at_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "query": query or None,
        "catalog_size": len(_CONSTELLATIONS),
        "iau_total": 88,
        "count": len(rows), "total_matched": total,
        "more_named": total > len(rows),
        "zero_results_named": total == 0,
        "zero_note": ("no catalog constellation matches; "
                      "catalog is 39 major constellations of "
                      "the 88 IAU ones, absence is not "
                      "evidence it does not exist"
                      if total == 0 else None),
        "constellations": rows,
        "model_note": "local curated catalog of 39 major "
                      "constellations; centre coordinates are "
                      "representative points precessed "
                      "approximately from J2000, NOT IAU "
                      "boundaries; areas/best months "
                      "approximate; no network rung",
        "provenance": _prov("constellations", now,
                            "local_computed", rung=None,
                            network="none claimed"),
    }


# -------------------------------------------------------------- deep_sky

# Messier deep-sky catalog (bright subset): (designation, common
# name, type, constellation, RA hours J2000, Dec deg J2000,
# visual magnitude approx, major-axis size arcmin approx,
# distance ly approx). Published approximate values; several
# distances/magnitudes are method-dependent — named in output.
_DEEP_SKY = (
    ("M1", "Crab Nebula", "supernova remnant", "Taurus",
     5.575, 22.014, 8.4, 7, 6500),
    ("M3", "", "globular cluster", "Canes Venatici",
     13.703, 28.377, 6.2, 18, 33900),
    ("M5", "", "globular cluster", "Serpens",
     15.310, 2.083, 5.6, 17, 24500),
    ("M6", "Butterfly Cluster", "open cluster", "Scorpius",
     17.667, -32.217, 4.2, 25, 1600),
    ("M7", "Ptolemy Cluster", "open cluster", "Scorpius",
     17.897, -34.800, 3.3, 80, 980),
    ("M8", "Lagoon Nebula", "emission nebula", "Sagittarius",
     18.063, -24.383, 6.0, 90, 4100),
    ("M11", "Wild Duck Cluster", "open cluster", "Scutum",
     18.851, -6.271, 6.3, 14, 6200),
    ("M13", "Great Hercules Cluster", "globular cluster",
     "Hercules", 16.695, 36.460, 5.8, 20, 22200),
    ("M16", "Eagle Nebula", "emission nebula", "Serpens",
     18.314, -13.807, 6.4, 7, 7000),
    ("M17", "Omega Nebula", "emission nebula", "Sagittarius",
     18.347, -16.172, 6.0, 11, 5500),
    ("M20", "Trifid Nebula", "emission nebula", "Sagittarius",
     18.043, -23.030, 6.3, 28, 5200),
    ("M22", "Great Sagittarius Cluster", "globular cluster",
     "Sagittarius", 18.606, -23.905, 5.1, 32, 10600),
    ("M27", "Dumbbell Nebula", "planetary nebula", "Vulpecula",
     19.993, 22.721, 7.5, 8, 1360),
    ("M31", "Andromeda Galaxy", "spiral galaxy", "Andromeda",
     0.712, 41.269, 3.4, 178, 2540000),
    ("M33", "Triangulum Galaxy", "spiral galaxy", "Triangulum",
     1.564, 30.660, 5.7, 73, 2730000),
    ("M35", "", "open cluster", "Gemini",
     6.149, 24.333, 5.3, 28, 2800),
    ("M36", "Pinwheel Cluster", "open cluster", "Auriga",
     5.602, 34.141, 6.3, 12, 4100),
    ("M37", "", "open cluster", "Auriga",
     5.873, 32.553, 5.6, 24, 4500),
    ("M42", "Orion Nebula", "emission nebula", "Orion",
     5.588, -5.391, 4.0, 85, 1344),
    ("M44", "Beehive Cluster", "open cluster", "Cancer",
     8.668, 19.983, 3.7, 95, 610),
    ("M45", "Pleiades", "open cluster", "Taurus",
     3.783, 24.117, 1.6, 110, 444),
    ("M51", "Whirlpool Galaxy", "spiral galaxy",
     "Canes Venatici", 13.498, 47.195, 8.4, 11, 23000000),
    ("M57", "Ring Nebula", "planetary nebula", "Lyra",
     18.893, 33.029, 8.8, 1.4, 2300),
    ("M63", "Sunflower Galaxy", "spiral galaxy",
     "Canes Venatici", 13.264, 42.029, 8.6, 12, 29000000),
    ("M64", "Black Eye Galaxy", "spiral galaxy", "Coma Berenices",
     12.945, 21.683, 8.5, 11, 17000000),
    ("M65", "", "spiral galaxy", "Leo",
     11.315, 13.092, 9.3, 10, 35000000),
    ("M66", "", "spiral galaxy", "Leo",
     11.337, 12.991, 8.9, 9, 36000000),
    ("M81", "Bode's Galaxy", "spiral galaxy", "Ursa Major",
     9.926, 69.065, 6.9, 27, 11800000),
    ("M82", "Cigar Galaxy", "starburst galaxy", "Ursa Major",
     9.931, 69.680, 8.4, 11, 12000000),
    ("M83", "Southern Pinwheel Galaxy", "spiral galaxy",
     "Hydra", 13.617, -29.865, 7.5, 13, 15000000),
    ("M87", "", "elliptical galaxy", "Virgo",
     12.514, 12.391, 8.6, 7, 53500000),
    ("M92", "", "globular cluster", "Hercules",
     17.285, 43.136, 6.4, 14, 26700),
    ("M97", "Owl Nebula", "planetary nebula", "Ursa Major",
     11.245, 55.019, 9.9, 3.4, 2030),
    ("M101", "Pinwheel Galaxy", "spiral galaxy", "Ursa Major",
     14.054, 54.349, 7.9, 29, 21000000),
    ("M104", "Sombrero Galaxy", "spiral galaxy", "Virgo",
     12.667, -11.623, 8.0, 9, 29000000),
    ("M106", "", "spiral galaxy", "Canes Venatici",
     12.317, 47.304, 8.4, 18, 24000000),
)
DEEP_SKY_NAMES = tuple(
    row[1] for row in _DEEP_SKY if row[1])


def _angular_separation_deg(ra1: float, dec1: float,
                            ra2: float, dec2: float) -> float:
    cos_sep = (math.sin(dec1) * math.sin(dec2)
               + math.cos(dec1) * math.cos(dec2)
               * math.cos(ra1 - ra2))
    return math.degrees(math.acos(
        max(-1.0, min(1.0, cos_sep))))


def _deep_sky(query: str, limit: int, lat: float | None,
              lon: float | None, now: float) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    needle = query.strip().lower().replace(" ", "")
    matched = []
    for row in _DEEP_SKY:
        designation, name, kind, constellation = row[:4]
        haystacks = (designation.lower(),
                     name.lower().replace(" ", ""),
                     kind.lower().replace(" ", ""),
                     constellation.lower().replace(" ", ""))
        if not needle or any(needle in h for h in haystacks):
            matched.append(row)
    matched.sort(key=lambda row: row[6])
    sun = _sun_state_of_date(when)
    moon = moon_state(when)
    rows = []
    for (designation, name, kind, constellation, ra_h, dec_deg,
         magnitude, size_arcmin, distance_ly) in matched:
        ra_rad, dec_rad = _precess_j2000(
            math.radians(ra_h * 15.0), math.radians(dec_deg),
            when)
        moon_sep = _angular_separation_deg(
            ra_rad, dec_rad, moon["_ra_rad"], moon["_dec_rad"])
        row: dict[str, Any] = {
            "designation": designation,
            "name": name or None,
            "type": kind, "constellation": constellation,
            "visual_magnitude_approx": magnitude,
            "size_arcmin_approx": size_arcmin,
            "distance_ly_approx": distance_ly,
            "right_ascension_hours_j2000": ra_h,
            "declination_deg_j2000": dec_deg,
            "right_ascension_hours_date": round(
                math.degrees(ra_rad) / 15.0, 3),
            "declination_deg_date": round(
                math.degrees(dec_rad), 2),
            "moon_separation_deg_approx": round(moon_sep, 1),
            "moon_illumination_percent":
                moon["illumination_percent"],
            "moon_interference": (
                "bright Moon close by: faint detail washed out"
                if moon["illumination_percent"] > 60
                and moon_sep < 40 else
                "Moon not a major factor by phase/separation; "
                "local sky brightness not assessed"),
            "provenance": _prov(
                "deep_sky", now, "local_computed", rung=None,
                network="none claimed"),
        }
        if lat is not None:
            view = _alt_az(ra_rad, dec_rad, when, lat, lon)
            sun_view = _alt_az(sun["_ra_rad"], sun["_dec_rad"],
                               when, lat, lon)
            row["observer"] = {"latitude": lat,
                               "longitude": lon, **view}
            row["sun_elevation_deg"] = \
                sun_view["elevation_deg"]
            row["darkness"] = _darkness(
                sun_view["elevation_deg"])
            row["visible_now_assessment"] = (
                "above horizon in darkness/twilight; "
                "telescope/binocular need depends on "
                "magnitude/size, light pollution not assessed"
                if view["above_horizon"]
                and sun_view["elevation_deg"] < -6 else
                "not currently well placed (horizon or "
                "daylight/twilight — see fields)")
        rows.append(row)
    total = len(rows)
    rows = rows[:limit]
    return {
        "ok": True, "action": "deep_sky",
        "at_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "query": query or None,
        "catalog_size": len(_DEEP_SKY),
        "messier_total": 110,
        "count": len(rows), "total_matched": total,
        "more_named": total > len(rows),
        "zero_results_named": total == 0,
        "zero_note": ("no catalog object matches; catalog is "
                      "36 bright Messier objects of 110, "
                      "absence is not evidence it does not "
                      "exist" if total == 0 else None),
        "deep_sky": rows,
        "model_note": "local bright-Messier catalog (36 of "
                      "110); J2000 coordinates precessed "
                      "approximately to date; magnitudes, "
                      "sizes and distances are published "
                      "approximate values (method-dependent "
                      "for several); Moon separation uses the "
                      "truncated-Meeus moon (~degree); no "
                      "network rung",
        "provenance": _prov("deep_sky", now, "local_computed",
                            rung=None, network="none claimed"),
    }


# ------------------------------------------------------------------- sun

def _precession_longitude_deg(when: datetime) -> float:
    """General precession in longitude J2000 -> date (deg).

    The JPL Keplerian elements live in the J2000 ecliptic
    frame; tropical longitude / equinox-of-date RA need this
    correction (~0.36 deg by 2026, ~9 hours of season timing
    and ~1.4 minutes of equation of time if omitted).
    """
    jd = when.timestamp() / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    arcsec = 5038.47875 * t - 1.07259 * t * t
    return arcsec / 3600.0


def _sun_state_of_date(when: datetime) -> dict[str, Any]:
    """Keplerian Sun rotated from J2000 frame to date."""
    sun = dict(_sun_state(when))
    lon = (sun["ecliptic_longitude_deg"]
           + _precession_longitude_deg(when)) % 360.0
    ra, dec = _ecliptic_to_ra_dec(
        lon, sun["ecliptic_latitude_deg"], when)
    sun["ecliptic_longitude_deg"] = lon
    sun["_ra_rad"], sun["_dec_rad"] = ra, dec
    return sun


def _sun_elevation_deg(when: datetime, lat: float,
                       lon: float) -> float:
    sun = _sun_state_of_date(when)
    return _alt_az(sun["_ra_rad"], sun["_dec_rad"],
                   when, lat, lon)["elevation_deg"]


def _sun_day(when: datetime, lat: float, lon: float) -> dict:
    """Sunrise/sunset/twilight crossings on the UTC date.

    Scans the UTC day at 5-minute steps and bisects each
    threshold crossing on the Keplerian Sun; polar day/night
    and missing twilight are named from the day's elevation
    range, never invented. Times are UTC for the UTC date —
    the observer's local date may differ, named in output.
    """
    day_start = when.replace(hour=0, minute=0, second=0,
                             microsecond=0)
    samples = []
    for step in range(0, 24 * 60 + 1, 5):
        t = day_start + timedelta(minutes=step)
        samples.append((t, _sun_elevation_deg(t, lat, lon)))
    thresholds = {
        "sunrise_sunset": -0.833,  # refraction + semidiameter
        "civil_twilight": -6.0,
        "nautical_twilight": -12.0,
        "astronomical_twilight": -18.0,
    }
    crossings: dict[str, list] = {}
    for label, threshold in thresholds.items():
        found = []
        for (t0, e0), (t1, e1) in zip(samples, samples[1:]):
            if (e0 - threshold) * (e1 - threshold) > 0 \
                    or e0 == e1:
                continue
            lo, hi = t0, t1
            for _ in range(40):
                mid = lo + (hi - lo) / 2
                e_mid = _sun_elevation_deg(mid, lat, lon)
                if (e_mid - threshold) * (e0 - threshold) <= 0:
                    hi = mid
                else:
                    lo = mid
            cross = lo + (hi - lo) / 2
            found.append({
                "at_utc_approx": cross.strftime(
                    "%Y-%m-%dT%H:%M:%SZ"),
                "direction": ("rising" if e1 > e0
                              else "setting"),
            })
        crossings[label] = found
    elevations = [e for _t, e in samples]
    max_t, max_e = max(samples, key=lambda s: s[1])
    min_t, min_e = min(samples, key=lambda s: s[1])
    # Refine solar noon (max elevation) by ternary search
    # around the sampled peak.
    lo = max_t - timedelta(minutes=5)
    hi = max_t + timedelta(minutes=5)
    for _ in range(40):
        m1 = lo + (hi - lo) / 3
        m2 = hi - (hi - lo) / 3
        if _sun_elevation_deg(m1, lat, lon) \
                < _sun_elevation_deg(m2, lat, lon):
            lo = m1
        else:
            hi = m2
    noon = lo + (hi - lo) / 2
    rising = [c for c in crossings["sunrise_sunset"]
              if c["direction"] == "rising"]
    setting = [c for c in crossings["sunrise_sunset"]
               if c["direction"] == "setting"]
    day_length_hours = None
    if rising and setting:
        fmt = "%Y-%m-%dT%H:%M:%SZ"
        rise_dt = datetime.strptime(
            rising[0]["at_utc_approx"], fmt).replace(
                tzinfo=timezone.utc)
        set_dt = datetime.strptime(
            setting[-1]["at_utc_approx"], fmt).replace(
                tzinfo=timezone.utc)
        if set_dt > rise_dt:
            day_length_hours = round(
                (set_dt - rise_dt).total_seconds() / 3600.0, 2)
    if min_e > -0.833:
        regime = "polar day: Sun never sets on this UTC date"
    elif max_e < -0.833:
        regime = "polar night: Sun never rises on this UTC date"
    elif min_e > -18.0:
        regime = ("no astronomical night: Sun never reaches "
                  "-18 deg on this UTC date (white nights / "
                  "persistent twilight)")
    else:
        regime = "normal day/night cycle on this UTC date"
    return {
        "utc_date": day_start.strftime("%Y-%m-%d"),
        "crossings_utc_approx": crossings,
        "sunrise_utc_approx": (rising[0]["at_utc_approx"]
                               if rising else None),
        "sunset_utc_approx": (setting[-1]["at_utc_approx"]
                              if setting else None),
        "day_length_hours_approx": day_length_hours,
        "solar_noon_utc_approx": noon.strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "max_elevation_deg": round(
            _sun_elevation_deg(noon, lat, lon), 2),
        "min_elevation_deg": round(min_e, 2),
        "regime": regime,
        "note": "times are for the UTC date at the observer "
                "point; local clock date/timezone conversion "
                "is not applied; sunrise/sunset use the "
                "standard -0.833 deg geometric threshold "
                "(refraction + semidiameter), terrain and "
                "weather not modelled",
    }


def _sun(lat: float | None, lon: float | None,
         now: float) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    sun = _sun_state_of_date(when)
    ra_deg = math.degrees(sun["_ra_rad"])
    dec_deg = math.degrees(sun["_dec_rad"])
    # Equation of time: mean longitude minus apparent RA.
    jd = when.timestamp() / 86400.0 + 2440587.5
    t = (jd - 2451545.0) / 36525.0
    mean_lon = (280.46646 + 36000.76983 * t) % 360.0
    eot_minutes = 4.0 * ((mean_lon - ra_deg + 180.0)
                         % 360.0 - 180.0)
    # Subsolar point: latitude = declination; longitude where
    # local sidereal time equals the Sun's RA.
    subsolar_lon = (ra_deg - math.degrees(_gmst_rad(when))
                    + 180.0) % 360.0 - 180.0
    out: dict[str, Any] = {
        "ok": True, "action": "sun",
        "at_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "right_ascension_hours": round(ra_deg / 15.0, 3),
        "declination_deg": round(dec_deg, 2),
        "ecliptic_longitude_deg": round(
            sun["ecliptic_longitude_deg"], 2),
        "tropical_zodiac_sign": _ZODIAC[
            int(sun["ecliptic_longitude_deg"] // 30) % 12],
        "distance_au": round(sun["distance_au"], 4),
        "distance_km": round(sun["distance_au"] * AU_KM),
        "light_time_minutes": round(
            sun["distance_au"] * AU_KM / 299792.458 / 60.0, 2),
        "angular_diameter_arcmin": round(
            sun["angular_diameter_arcmin"], 1),
        "equation_of_time_minutes_approx": round(
            eot_minutes, 1),
        "equation_of_time_note": "apparent minus mean solar "
                                 "time sign convention is "
                                 "named: positive means the "
                                 "sundial is ahead of the "
                                 "clock by this many minutes "
                                 "(approx)",
        "subsolar_point": {
            "latitude_deg": round(dec_deg, 2),
            "longitude_deg": round(subsolar_lon, 2)},
        "season_hemisphere_note": (
            "northern summer half (declination north)"
            if dec_deg > 0 else
            "southern summer half (declination south)"
            if dec_deg < 0 else "equinox declination"),
        "model_note": "local Keplerian Sun from JPL "
                      "approximate Earth elements (Earth-Moon "
                      "barycentre as Earth), precessed "
                      "from the J2000 frame to date; position "
                      "arcminute-class, sunrise/twilight "
                      "times minutes-class, no refraction "
                      "beyond the standard -0.833 deg "
                      "threshold, no terrain/weather; never "
                      "look at the Sun without proper solar "
                      "filters; no network rung",
        "provenance": _prov("sun", now, "local_computed",
                            rung=None, network="none claimed"),
    }
    if lat is not None:
        view = _alt_az(sun["_ra_rad"], sun["_dec_rad"],
                       when, lat, lon)
        out["observer"] = {"latitude": lat, "longitude": lon,
                           **view}
        out["darkness"] = _darkness(view["elevation_deg"])
        out["day"] = _sun_day(when, lat, lon)
    return out


# --------------------------------------------------------------- seasons

_SEASON_EVENTS = (
    (0.0, "March equinox", "equinox"),
    (90.0, "June solstice", "solstice"),
    (180.0, "September equinox", "equinox"),
    (270.0, "December solstice", "solstice"),
)
MAX_SEASON_DAYS = 1095


def _season_crossings(start: datetime, days: int) -> list:
    """Equinox/solstice instants by Sun-longitude bisection."""
    def longitude(when: datetime) -> float:
        return _sun_state_of_date(
            when)["ecliptic_longitude_deg"]

    end = start + timedelta(days=days)
    out = []
    when = start
    unwrapped = longitude(when)
    prev_when, prev_unwrapped = when, unwrapped
    while when < end:
        when = min(when + timedelta(days=2), end)
        angle = longitude(when)
        delta = (angle - unwrapped) % 360.0
        if delta > 180.0:
            delta -= 360.0
        unwrapped += delta
        for target, label, kind in _SEASON_EVENTS:
            k = math.floor((prev_unwrapped - target)
                           / 360.0) + 1
            threshold = k * 360.0 + target
            if prev_unwrapped < threshold <= unwrapped:
                lo, hi = prev_when, when
                lo_unwrapped = prev_unwrapped
                for _ in range(50):
                    mid = lo + (hi - lo) / 2
                    mid_angle = longitude(mid)
                    while mid_angle < lo_unwrapped - 180.0:
                        mid_angle += 360.0
                    while mid_angle > lo_unwrapped + 180.0:
                        mid_angle -= 360.0
                    if mid_angle < threshold:
                        lo, lo_unwrapped = mid, mid_angle
                    else:
                        hi = mid
                out.append((lo + (hi - lo) / 2, label, kind,
                            target))
        prev_when, prev_unwrapped = when, unwrapped
    return out


def _apsis_events(start: datetime, days: int) -> list:
    """Perihelion/aphelion by Earth-distance extremum scan."""
    def distance(when: datetime) -> float:
        return _sun_state(when)["distance_au"]

    end = start + timedelta(days=days)
    samples = []
    when = start
    while when <= end:
        samples.append((when, distance(when)))
        when += timedelta(days=2)
    out = []
    for i in range(1, len(samples) - 1):
        d_prev = samples[i][1] - samples[i - 1][1]
        d_next = samples[i + 1][1] - samples[i][1]
        if d_prev == 0 or d_prev * d_next > 0:
            continue
        kind = "perihelion" if d_prev < 0 else "aphelion"
        lo = samples[i - 1][0]
        hi = samples[i + 1][0]
        # Ternary refinement on the extremum.
        for _ in range(60):
            m1 = lo + (hi - lo) / 3
            m2 = hi - (hi - lo) / 3
            if kind == "perihelion":
                if distance(m1) < distance(m2):
                    hi = m2
                else:
                    lo = m1
            else:
                if distance(m1) > distance(m2):
                    hi = m2
                else:
                    lo = m1
        when_extreme = lo + (hi - lo) / 2
        if start <= when_extreme <= end:
            out.append((when_extreme, kind.capitalize(), kind,
                        distance(when_extreme)))
    return out


def _seasons(kind_filter: str, days: int, limit: int,
             now: float) -> dict:
    when = datetime.fromtimestamp(now, timezone.utc)
    sun = _sun_state_of_date(when)
    lon_now = sun["ecliptic_longitude_deg"]
    northern = ("spring" if lon_now < 90 else
                "summer" if lon_now < 180 else
                "autumn" if lon_now < 270 else "winter")
    southern = {"spring": "autumn", "summer": "winter",
                "autumn": "spring", "winter": "summer"}[northern]
    rows = []
    for event_when, label, kind, target in \
            _season_crossings(when, days):
        if kind_filter and kind != kind_filter:
            continue
        rows.append({
            "event": label, "kind": kind,
            "at_utc_approx": event_when.strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "days_from_now": round(
                (event_when - when).total_seconds()
                / 86400.0, 2),
            "sun_ecliptic_longitude_deg": target,
            "season_starting_northern": {
                "March equinox": "spring",
                "June solstice": "summer",
                "September equinox": "autumn",
                "December solstice": "winter"}[label],
            "season_starting_southern": {
                "March equinox": "autumn",
                "June solstice": "winter",
                "September equinox": "spring",
                "December solstice": "summer"}[label],
            "provenance": _prov(
                "seasons", now, "local_computed", rung=None,
                network="none claimed"),
        })
    for event_when, label, kind, dist_au in \
            _apsis_events(when, days):
        if kind_filter and kind != kind_filter:
            continue
        rows.append({
            "event": label, "kind": kind,
            "at_utc_approx": event_when.strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "days_from_now": round(
                (event_when - when).total_seconds()
                / 86400.0, 2),
            "earth_sun_distance_au": round(dist_au, 4),
            "note": ("Earth closest to the Sun; seasons are "
                     "caused by axial tilt, not distance"
                     if kind == "perihelion" else
                     "Earth farthest from the Sun; seasons "
                     "are caused by axial tilt, not distance"),
            "provenance": _prov(
                "seasons", now, "local_computed", rung=None,
                network="none claimed"),
        })
    rows.sort(key=lambda r: r["at_utc_approx"])
    total = len(rows)
    rows = rows[:limit]
    return {
        "ok": True, "action": "seasons",
        "at_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_days": days,
        "kind_filter": kind_filter or None,
        "current_astronomical_season": {
            "northern_hemisphere": northern,
            "southern_hemisphere": southern,
            "sun_ecliptic_longitude_deg": round(lon_now, 2),
            "note": "astronomical seasons by Sun longitude; "
                    "meteorological seasons and local climate "
                    "differ, named not modelled"},
        "count": len(rows), "total_events": total,
        "more_named": total > len(rows),
        "zero_results_named": total == 0,
        "events": rows,
        "model_note": "local Keplerian Sun (JPL approximate "
                      "Earth elements, precessed J2000->date "
                      "for tropical longitude); equinox/solstice "
                      "instants by ecliptic-longitude "
                      "bisection, perihelion/aphelion by "
                      "distance-extremum scan; timing "
                      "hours-class, not an almanac; no "
                      "network rung",
        "provenance": _prov("seasons", now, "local_computed",
                            rung=None, network="none claimed"),
    }


# ------------------------------------------- people / stations (LL2)
#
# Launch Library 2 is already an allowlisted rung host for
# launches/launch_detail; these actions add no new host. The
# anonymous tier is rate-limited: a 429 surfaces as rung_failed
# through the dispatcher, never as an invented crew list. Field
# shapes are parsed defensively (status/type/agency may be
# objects or strings across LL2 versions; nationality may be a
# string, a list of strings, or a list of objects) and unpublished
# fields stay null, named, never filled.

def _name_of(value: Any) -> str | None:
    if isinstance(value, dict):
        name = value.get("name")
        return name if isinstance(name, str) and name else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _str_list(value: Any) -> list:
    out = []
    if isinstance(value, str) and value.strip():
        out.append(value.strip())
    elif isinstance(value, list):
        for item in value:
            name = _name_of(item)
            if name and name not in out:
                out.append(name)
    return out


def _duration_days(value: Any) -> float | None:
    """Parse an LL2 duration to days, or None (raw preserved).

    Accepts ISO-8601 durations (``P123DT4H5M6S``, ``P1Y2M3D``),
    Django/DRF timedelta strings (``123 days, 4:05:06``), and
    plain seconds. Years/months use 365.25/30.44-day means and
    the result is labelled approximate by callers.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and math.isfinite(value):
        return round(float(value) / 86400.0, 2)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    m = re.fullmatch(
        r"P(?:(\d+(?:\.\d+)?)Y)?(?:(\d+(?:\.\d+)?)M)?"
        r"(?:(\d+(?:\.\d+)?)W)?(?:(\d+(?:\.\d+)?)D)?"
        r"(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?"
        r"(?:(\d+(?:\.\d+)?)S)?)?", text)
    if m and any(m.groups()):
        years, months, weeks, days, hours, minutes, seconds = (
            float(g) if g else 0.0 for g in m.groups())
        return round(years * 365.25 + months * 30.44
                     + weeks * 7.0 + days + hours / 24.0
                     + minutes / 1440.0 + seconds / 86400.0, 2)
    m = re.fullmatch(
        r"(?:(\d+) days?, )?(\d+):(\d{2}):(\d{2})"
        r"(?:\.\d+)?", text)
    if m:
        days = int(m.group(1) or 0)
        return round(days + int(m.group(2)) / 24.0
                     + int(m.group(3)) / 1440.0
                     + int(m.group(4)) / 86400.0, 2)
    return None


def _truncated(value: Any, cap: int) -> dict | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    return {"text": text[:cap], "full_chars": len(text),
            "truncated_named": len(text) > cap}


def _people_in_space(query: str, limit: int, fetch: Callable,
                     now: float, evidence: str) -> dict:
    qs = urllib.parse.urlencode(
        {"in_space": "true", "limit": MAX_LIMIT})
    data = fetch("https://ll.thespacedevs.com/2.2.0/astronaut/"
                 f"?{qs}")
    if not isinstance(data, dict) \
            or not isinstance(data.get("results"), list):
        raise ValueError("people-in-space rung returned no "
                         "results list")
    needle = query.strip().lower()
    rows = []
    skipped_nameless = 0
    anomalies = 0
    for item in data["results"]:
        if not isinstance(item, dict) or not item.get("name"):
            skipped_nameless += 1
            continue
        if item.get("in_space") is False:
            anomalies += 1
        agency = item.get("agency")
        row = {
            "name": item.get("name"),
            "agency": _name_of(agency),
            "agency_abbrev": (agency.get("abbrev")
                              if isinstance(agency, dict)
                              else None),
            "status": _name_of(item.get("status")),
            "type": _name_of(item.get("type")),
            "nationality": _str_list(item.get("nationality")),
            "in_space_as_published": item.get("in_space"),
            "flights_count": _to_float(
                item.get("flights_count")),
            "landings_count": _to_float(
                item.get("landings_count")),
            "first_flight_utc": item.get("first_flight"),
            "last_flight_utc": item.get("last_flight"),
            "time_in_space_raw": item.get("time_in_space"),
            "time_in_space_days_approx": _duration_days(
                item.get("time_in_space")),
            "eva_time_raw": item.get("eva_time"),
            "eva_time_days_approx": _duration_days(
                item.get("eva_time")),
            "bio": _truncated(item.get("bio"), 300),
            "wiki": item.get("wiki"),
            "provenance": _prov("people_in_space", now,
                                evidence),
        }
        if needle and needle not in " ".join(
                str(row[k] or "") for k in
                ("name", "agency", "status", "type")).lower() \
                and needle not in " ".join(
                    row["nationality"]).lower():
            continue
        rows.append(row)
    total = data.get("count")
    matched = len(rows)
    rows = rows[:limit]
    return {
        "ok": True, "action": "people_in_space",
        "query": query or None,
        "count": len(rows), "matched_in_page": matched,
        "total_in_space_as_published": total,
        "page_cap": MAX_LIMIT,
        "more_named": (isinstance(total, int)
                       and total > len(rows)),
        "truncation_note": (
            "rung page cap is 25 and the published total "
            "exceeds the rows returned; the remainder is "
            "named here, not silently dropped"
            if isinstance(total, int) and total > MAX_LIMIT
            else None),
        "zero_results_named": len(rows) == 0,
        "skipped_nameless_rows": skipped_nameless,
        "in_space_false_anomalies_in_page": anomalies,
        "anomaly_note": (
            "rows published with in_space=false inside an "
            "in_space=true page are kept and counted, never "
            "silently corrected" if anomalies else None),
        "people": rows,
        "note": "null fields are unpublished by the rung, "
                "never filled; cumulative durations are "
                "parsed from the published raw value "
                "(years/months at mean lengths, approximate); "
                "the in_space flag is as published by the "
                "rung and not independently verified (the "
                "rung has published historical/non-crew "
                "entries with the flag set); query filters "
                "the fetched page only",
        "provenance": _prov("people_in_space", now, evidence),
    }


def _stations(query: str, limit: int, fetch: Callable,
              now: float, evidence: str) -> dict:
    qs = urllib.parse.urlencode({"limit": MAX_LIMIT})
    data = fetch("https://ll.thespacedevs.com/2.2.0/"
                 f"spacestation/?{qs}")
    if not isinstance(data, dict) \
            or not isinstance(data.get("results"), list):
        raise ValueError("stations rung returned no results "
                         "list")
    needle = query.strip().lower()
    rows = []
    skipped_nameless = 0
    for item in data["results"]:
        if not isinstance(item, dict) or not item.get("name"):
            skipped_nameless += 1
            continue
        expeditions = item.get("active_expeditions")
        if isinstance(expeditions, list):
            expedition_names = _str_list(expeditions)
            expedition_count = len(expeditions)
        elif isinstance(expeditions, int) \
                and not isinstance(expeditions, bool):
            expedition_names = []
            expedition_count = expeditions
        else:
            expedition_names = []
            expedition_count = None
        owners = _str_list(item.get("owners"))
        row = {
            "name": item.get("name"),
            "status": _name_of(item.get("status")),
            "type": _name_of(item.get("type")),
            "founded_utc": item.get("founded"),
            "deorbited_utc": item.get("deorbited"),
            "orbit": _name_of(item.get("orbit")),
            "owners": owners,
            "active_expeditions_count": expedition_count,
            "active_expeditions": expedition_names,
            "description": _truncated(
                item.get("description"), 500),
            "provenance": _prov("stations", now, evidence),
        }
        row["active_as_published"] = bool(
            row["deorbited_utc"] is None
            and (row["status"] or "").lower()
            not in ("deorbited", "destroyed", "retired"))
        if needle and needle not in " ".join(
                [str(row[k] or "") for k in
                 ("name", "status", "type")]
                + owners).lower():
            continue
        rows.append(row)
    # Active first, then earliest founded; unpublished dates last.
    rows.sort(key=lambda r: (
        not r["active_as_published"],
        r["founded_utc"] or "9999"))
    total = data.get("count")
    matched = len(rows)
    rows = rows[:limit]
    return {
        "ok": True, "action": "stations",
        "query": query or None,
        "count": len(rows), "matched_in_page": matched,
        "total_stations_as_published": total,
        "page_cap": MAX_LIMIT,
        "more_named": (isinstance(total, int)
                       and total > len(rows)),
        "truncation_note": (
            "rung page cap is 25 and the published total "
            "exceeds the rows returned; sorting/filtering "
            "covers the fetched page only, named here"
            if isinstance(total, int) and total > MAX_LIMIT
            else None),
        "zero_results_named": len(rows) == 0,
        "skipped_nameless_rows": skipped_nameless,
        "stations": rows,
        "note": "active_as_published is derived from the "
                "published status/deorbited fields (rule "
                "named, not a rung field); null fields are "
                "unpublished, never filled; query filters "
                "the fetched page only",
        "provenance": _prov("stations", now, evidence),
    }


# ------------------------------------------------------- conjunctions
#
# Close approaches computed from the same local series as the
# planets/moon/sun actions, rotated into a consistent of-date
# frame (planet ecliptic longitude gets the precession correction
# the sun action already applies; without it planet-Moon
# separations would carry a ~0.36 deg frame error in 2026).
# Sampling + ternary refinement finds minima; it is not an
# almanac and inherited accuracy is named in every output.

_CONJUNCTION_THRESHOLDS = {"planet_planet": 5.0,
                           "planet_moon": 10.0,
                           "planet_sun": 5.0}


def _body_positions(when: datetime) -> dict:
    """Of-date RA/Dec (rad) for planets + Moon + Sun."""
    ex, ey, ez = _heliocentric_ecliptic_au("Earth", when)
    precession = _precession_longitude_deg(when)
    out = {}
    for name in PLANET_NAMES:
        px, py, pz = _heliocentric_ecliptic_au(name, when)
        gx, gy, gz = px - ex, py - ey, pz - ez
        dist = math.sqrt(gx * gx + gy * gy + gz * gz)
        lon = (math.degrees(math.atan2(gy, gx))
               + precession) % 360.0
        lat = math.degrees(math.asin(gz / dist))
        out[name] = _ecliptic_to_ra_dec(lon, lat, when)
    moon = moon_state(when)
    out["Moon"] = (moon["_ra_rad"], moon["_dec_rad"])
    sun = _sun_state_of_date(when)
    out["Sun"] = (sun["_ra_rad"], sun["_dec_rad"])
    return out


def _pair_kind(a: str, b: str) -> str:
    if "Moon" in (a, b):
        return "planet_moon"
    if "Sun" in (a, b):
        return "planet_sun"
    return "planet_planet"


def _conjunctions(kind_filter: str, days: int, limit: int,
                  sort: str, lat: float | None,
                  lon: float | None, now: float) -> dict:
    start = datetime.fromtimestamp(now, timezone.utc)
    end = start + timedelta(days=days)
    step_hours = 6 if days <= 120 else 12
    bodies = list(PLANET_NAMES) + ["Moon", "Sun"]
    if kind_filter in ("", "planet", "moon", "sun"):
        pairs = [(a, b) for i, a in enumerate(bodies)
                 for b in bodies[i + 1:]
                 if not (a == "Moon" and b == "Sun")]
        if kind_filter == "planet":
            pairs = [p for p in pairs
                     if _pair_kind(*p) == "planet_planet"]
        elif kind_filter == "moon":
            pairs = [p for p in pairs
                     if _pair_kind(*p) == "planet_moon"]
        elif kind_filter == "sun":
            pairs = [p for p in pairs
                     if _pair_kind(*p) == "planet_sun"]
    else:
        focus = kind_filter.title()
        pairs = [(focus, other) for other in bodies
                 if other != focus]
    samples = []
    when = start
    while when <= end:
        samples.append((when, _body_positions(when)))
        when += timedelta(hours=step_hours)
    if samples[-1][0] < end:
        samples.append((end, _body_positions(end)))

    def single(name: str, at: datetime) -> tuple:
        if name == "Moon":
            moon = moon_state(at)
            return moon["_ra_rad"], moon["_dec_rad"]
        if name == "Sun":
            sun = _sun_state_of_date(at)
            return sun["_ra_rad"], sun["_dec_rad"]
        ex, ey, ez = _heliocentric_ecliptic_au("Earth", at)
        px, py, pz = _heliocentric_ecliptic_au(name, at)
        gx, gy, gz = px - ex, py - ey, pz - ez
        dist = math.sqrt(gx * gx + gy * gy + gz * gz)
        lon = (math.degrees(math.atan2(gy, gx))
               + _precession_longitude_deg(at)) % 360.0
        lat = math.degrees(math.asin(gz / dist))
        return _ecliptic_to_ra_dec(lon, lat, at)

    def separation(pair: tuple, at: datetime) -> float:
        ra1, dec1 = single(pair[0], at)
        ra2, dec2 = single(pair[1], at)
        return _angular_separation_deg(ra1, dec1, ra2, dec2)

    def refine(pair: tuple, lo: datetime,
               hi: datetime) -> tuple:
        for _ in range(40):
            m1 = lo + (hi - lo) / 3
            m2 = hi - (hi - lo) / 3
            if separation(pair, m1) < separation(pair, m2):
                hi = m2
            else:
                lo = m1
        at = lo + (hi - lo) / 2
        return at, separation(pair, at)

    events = []
    closest = None
    for pair in pairs:
        series = [
            (t, _angular_separation_deg(
                pos[pair[0]][0], pos[pair[0]][1],
                pos[pair[1]][0], pos[pair[1]][1]))
            for t, pos in samples]
        kind = _pair_kind(*pair)
        threshold = _CONJUNCTION_THRESHOLDS[kind]
        pair_events = []
        for i in range(1, len(series) - 1):
            if series[i][1] <= series[i - 1][1] \
                    and series[i][1] <= series[i + 1][1]:
                at, sep = refine(pair, series[i - 1][0],
                                 series[i + 1][0])
                if start <= at <= end:
                    pair_events.append((at, sep))
        # Window-edge minima count too, refined on the edge
        # bracket, so a conjunction at the boundary is not lost.
        for edge in (0, len(series) - 1):
            neighbour = 1 if edge == 0 else len(series) - 2
            if series[edge][1] <= series[neighbour][1]:
                lo = min(series[edge][0], series[neighbour][0])
                hi = max(series[edge][0], series[neighbour][0])
                at, sep = refine(pair, lo, hi)
                if start <= at <= end:
                    pair_events.append((at, sep))
        pair_events.sort(key=lambda e: e[1])
        deduped = []
        for at, sep in pair_events:
            if any(abs((at - kept[0]).total_seconds())
                   < 2 * 86400 for kept in deduped):
                continue
            deduped.append((at, sep))
        for at, sep in deduped:
            candidate = (sep, at, pair, kind)
            if closest is None or sep < closest[0]:
                closest = candidate
            if sep <= threshold:
                events.append(candidate)
    events.sort(key=lambda e: e[0] if sort == "dist" else e[1])

    def row_for(sep: float, at: datetime, pair: tuple,
                kind: str) -> dict:
        positions = _body_positions(at)
        row: dict[str, Any] = {
            "bodies": list(pair), "kind": kind,
            "closest_utc_approx": at.strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "days_from_now": round(
                (at - start).total_seconds() / 86400.0, 2),
            "separation_deg_approx": round(sep, 2),
            "threshold_deg": _CONJUNCTION_THRESHOLDS[kind],
            "within_threshold": (
                sep <= _CONJUNCTION_THRESHOLDS[kind]),
            "at_window_edge": bool(
                (at - start).total_seconds()
                < step_hours * 3600
                or (end - at).total_seconds()
                < step_hours * 3600),
            "visibility_note": (
                "solar conjunction: lost in solar glare, "
                "not an observing target"
                if kind == "planet_sun" else
                "Moon pairing: lunar glare and phase decide "
                "visibility; see moon action"
                if kind == "planet_moon" else
                "planet pairing: horizon and darkness at "
                "closest approach decide visibility"),
            "provenance": _prov(
                "conjunctions", now, "local_computed",
                rung=None, network="none claimed"),
        }
        if lat is not None:
            sun_view = _alt_az(positions["Sun"][0],
                               positions["Sun"][1], at,
                               lat, lon)
            row["observer"] = {
                "latitude": lat, "longitude": lon,
                "bodies": {
                    name: _alt_az(positions[name][0],
                                  positions[name][1], at,
                                  lat, lon)
                    for name in pair},
                "sun_elevation_deg":
                    sun_view["elevation_deg"],
                "darkness": _darkness(
                    sun_view["elevation_deg"]),
            }
        return row

    total = len(events)
    rows = [row_for(sep, at, pair, kind)
            for sep, at, pair, kind in events[:limit]]
    return {
        "ok": True, "action": "conjunctions",
        "at_utc": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_days": days, "kind_filter": kind_filter or None,
        "sort": sort, "scan_step_hours": step_hours,
        "thresholds_deg": dict(_CONJUNCTION_THRESHOLDS),
        "count": len(rows), "total_events": total,
        "more_named": total > len(rows),
        "zero_results_named": total == 0,
        "zero_note": ("no close approach clears its kind "
                      "threshold in the window; the closest "
                      "approach found is reported below, not "
                      "hidden" if total == 0 else None),
        "closest_approach_in_window": (
            row_for(closest[0], closest[1], closest[2],
                    closest[3]) if closest else None),
        "conjunctions": rows,
        "model_note": "local scan (6h steps to 120d, 12h "
                      "beyond) + ternary refinement over the "
                      "Keplerian planet series, truncated-"
                      "Meeus moon and Keplerian Sun in a "
                      "consistent of-date frame; planet "
                      "positions arcminute-to-fraction-of-"
                      "degree, Moon ~degree, so separations "
                      "and closest times are approximate "
                      "(Moon pairings hours-class); Moon-Sun "
                      "pairings are the eclipses action, "
                      "excluded here; minima at the window "
                      "edge are flagged at_window_edge (true "
                      "closest may lie just outside); not "
                      "an almanac, no "
                      "network rung",
        "provenance": _prov("conjunctions", now,
                            "local_computed", rung=None,
                            network="none claimed"),
    }


# ----------------------------------------------------- observing plan
#
# Ranked tonight plan composed from the local catalogs/series.
# The score is a published heuristic, never a measurement: every
# component is in the row so the ranking can be argued with.
# Planet magnitudes are typical values (they vary with phase and
# distance), labelled approximate; weather, light pollution and
# horizon obstruction are not assessed, named in output.

_PLANET_TYPICAL_MAG = {"Mercury": 0.0, "Venus": -4.0,
                       "Mars": 0.0, "Jupiter": -2.0,
                       "Saturn": 0.5, "Uranus": 5.7,
                       "Neptune": 7.8}
_PLAN_KINDS = ("planet", "moon", "star", "deep_sky",
               "constellation")


def _darkness_window(start: datetime, lat: float,
                     lon: float) -> dict:
    """Next astronomical-night window in 36h, or darkest span."""
    step = timedelta(minutes=10)
    samples = []
    when = start
    horizon = start + timedelta(hours=36)
    while when <= horizon:
        samples.append((when, _sun_elevation_deg(when, lat, lon)))
        when += step
    night = [(t, e) for t, e in samples if e < -18.0]
    if night:
        # First contiguous run of astronomical night.
        run_start = night[0][0]
        run_end = night[0][0]
        for t, _e in night[1:]:
            if t - run_end > step * 1.5:
                break
            run_end = t
        return {
            "kind": "astronomical_night",
            "start_utc_approx": run_start.strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "end_utc_approx": run_end.strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "duration_hours_approx": round(
                (run_end - run_start).total_seconds() / 3600.0,
                2),
            "already_in_progress": run_start <= start,
            "_start": run_start, "_end": run_end,
        }
    # First local minimum (tonight), not the global minimum
    # 36h out, so the plan is for the coming night.
    darkest_t, darkest_e = min(samples, key=lambda s: s[1])
    for i in range(1, len(samples) - 1):
        if samples[i][1] <= samples[i - 1][1] \
                and samples[i][1] <= samples[i + 1][1]:
            darkest_t, darkest_e = samples[i]
            break
    win_start = max(start, darkest_t - timedelta(hours=1))
    win_end = min(horizon, darkest_t + timedelta(hours=1))
    return {
        "kind": "no_astronomical_night_darkest_window",
        "start_utc_approx": win_start.strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "end_utc_approx": win_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duration_hours_approx": round(
            (win_end - win_start).total_seconds() / 3600.0, 2),
        "darkest_sun_elevation_deg": round(darkest_e, 2),
        "darkness_at_darkest": _darkness(darkest_e),
        "regime_note": "Sun never reaches -18 deg in the next "
                       "36h at this point (white nights / "
                       "polar day); the darkest 2h span is "
                       "used and named, faint targets will "
                       "wash out",
        "_start": win_start, "_end": win_end,
    }


def _observing_plan(kind_filter: str, limit: int, lat: float,
                    lon: float, now: float) -> dict:
    start = datetime.fromtimestamp(now, timezone.utc)
    window = _darkness_window(start, lat, lon)
    win_start, win_end = window.pop("_start"), window.pop("_end")
    mid = win_start + (win_end - win_start) / 2
    positions = _body_positions(mid)
    moon = moon_state(mid)
    moon_ra, moon_dec = positions["Moon"]
    candidates = []

    def add(target: str, kind: str, detail: str,
            ra_rad: float, dec_rad: float,
            magnitude: float | None, magnitude_note: str,
            class_bonus: float) -> None:
        if kind_filter and kind != kind_filter:
            return
        best = None
        when = win_start
        while when <= win_end:
            view = _alt_az(ra_rad, dec_rad, when, lat, lon)
            if best is None \
                    or view["elevation_deg"] > best[1][
                        "elevation_deg"]:
                best = (when, view)
            when += timedelta(minutes=30)
        best_when, best_view = best
        if best_view["elevation_deg"] <= 10.0:
            return
        altitude_score = min(
            best_view["elevation_deg"], 60.0) / 60.0 * 40.0
        if magnitude is None:
            brightness_score = 10.0
        else:
            brightness_score = max(
                0.0, min(1.0, (7.0 - magnitude) / 7.0)) * 35.0
        moon_sep = _angular_separation_deg(
            ra_rad, dec_rad, moon_ra, moon_dec)
        if kind == "moon":
            moon_penalty = 0.0
        else:
            factor = 2.0 if kind == "deep_sky" else 1.0
            moon_penalty = (
                moon["illumination_fraction"]
                * max(0.0, 1.0 - moon_sep / 90.0)
                * 20.0 * factor)
        score = (altitude_score + brightness_score
                 + class_bonus - moon_penalty)
        candidates.append({
            "target": target, "kind": kind, "detail": detail,
            "magnitude_approx": magnitude,
            "magnitude_note": magnitude_note,
            "best_at_utc_approx": best_when.strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "best_elevation_deg": best_view["elevation_deg"],
            "azimuth_deg_at_best": best_view["azimuth_deg"],
            "direction_at_best": best_view["direction"],
            "moon_separation_deg_approx": round(moon_sep, 1),
            "score_approx": round(score, 1),
            "score_components": {
                "altitude_0_40": round(altitude_score, 1),
                "brightness_0_35": round(brightness_score, 1),
                "class_bonus": class_bonus,
                "moon_penalty": round(-moon_penalty, 1),
            },
            "provenance": _prov(
                "observing_plan", now, "local_computed",
                rung=None, network="none claimed"),
        })

    for name in PLANET_NAMES:
        ra_rad, dec_rad = positions[name]
        state = planet_state(name, mid)
        add(name, "planet",
            f"{state['kind']}; elongation "
            f"{state['elongation_deg']} deg "
            f"{state['elongation_side']}; "
            f"{state['visibility_class']}",
            ra_rad, dec_rad, _PLANET_TYPICAL_MAG[name],
            "typical magnitude; actual varies with phase/"
            "distance, not computed here", 5.0)
    add("Moon", "moon",
        f"{moon['phase_name']}, "
        f"{moon['illumination_percent']}% illuminated, "
        f"{moon['distance_km']} km",
        moon_ra, moon_dec, None,
        "no magnitude claimed; brightness score is a fixed "
        "mid value, phase/illumination in detail", 5.0)
    for (name, constellation, ra_h, dec_deg, magnitude,
         spectral, _dist, _var) in _BRIGHT_STARS:
        ra_rad, dec_rad = _precess_j2000(
            math.radians(ra_h * 15.0), math.radians(dec_deg),
            mid)
        add(name, "star", f"{constellation}; {spectral}",
            ra_rad, dec_rad, magnitude,
            "catalog magnitude (variable stars vary)", 5.0)
    for (designation, name, kind, constellation, ra_h,
         dec_deg, magnitude, size_arcmin,
         _dist) in _DEEP_SKY:
        ra_rad, dec_rad = _precess_j2000(
            math.radians(ra_h * 15.0), math.radians(dec_deg),
            mid)
        add(designation + (f" {name}" if name else ""),
            "deep_sky",
            f"{kind} in {constellation}; "
            f"~{size_arcmin} arcmin",
            ra_rad, dec_rad, magnitude,
            "catalog approximate magnitude", 0.0)
    for (name, abbr, ra_h, dec_deg, _area,
         brightest) in _CONSTELLATIONS:
        ra_rad, dec_rad = _precess_j2000(
            math.radians(ra_h * 15.0), math.radians(dec_deg),
            mid)
        add(name, "constellation",
            f"{abbr}; centre point, brightest {brightest}; "
            "constellation spans many degrees around centre",
            ra_rad, dec_rad, 2.5,
            "pseudo-magnitude for ranking only; a "
            "constellation has no single magnitude", -5.0)
    candidates.sort(key=lambda r: -r["score_approx"])
    total = len(candidates)
    rows = candidates[:limit]
    return {
        "ok": True, "action": "observing_plan",
        "at_utc": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "observer": {"latitude": lat, "longitude": lon},
        "kind_filter": kind_filter or None,
        "darkness_window": window,
        "window_mid_utc_approx": mid.strftime(
            "%Y-%m-%dT%H:%M:%SZ"),
        "moon_at_window_mid": {
            "phase_name": moon["phase_name"],
            "illumination_percent":
                moon["illumination_percent"],
            "distance_km": moon["distance_km"],
        },
        "elevation_threshold_deg": 10.0,
        "count": len(rows),
        "total_above_threshold": total,
        "more_named": total > len(rows),
        "zero_results_named": total == 0,
        "zero_note": ("no catalog target clears 10 deg "
                      "elevation in the darkness window at "
                      "this point; absence is about geometry/"
                      "catalog scope, not the sky being empty"
                      if total == 0 else None),
        "targets": rows,
        "model_note": "local heuristic ranking, every score "
                      "component published: altitude (best "
                      "in window, 30-min samples) + "
                      "brightness proxy (catalog magnitudes; "
                      "planet typical magnitudes) + class "
                      "bonus - Moon-interference penalty "
                      "(illumination x separation, doubled "
                      "for deep-sky); positions at window "
                      "mid from the Keplerian/truncated-"
                      "Meeus series and precessed catalogs; "
                      "weather, light pollution, horizon "
                      "obstruction and refraction not "
                      "assessed; no network rung",
        "provenance": _prov("observing_plan", now,
                            "local_computed", rung=None,
                            network="none claimed"),
    }


# ------------------------------------------------------------------ ask

# ------------------------------------------------- comets / aurora /
# --------------------------------------- alerts / launch windows
#
# Successor-6 actions. Every rung is keyless and on a host the
# organ already allowlists (JPL SBDB, NOAA SWPC, Launch
# Library 2) — no new hosts, no keys. Provenance on every row;
# evidence is "live" only via the default fetcher.

def _parse_utc(value: Any) -> datetime | None:
    """Parse the timestamp spellings the rungs publish, or None.

    ISO-8601 with Z/offset, SWPC ``YYYY-MM-DD HH:MM:SS.fff``
    (UTC, no offset published), and JPL CAD ``YYYY-Mon-DD
    HH:MM``. Naive results are read as UTC — that is what
    those rungs publish, named here rather than assumed
    silently. Unparseable stays None; callers keep the raw.
    """
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(
            text.replace("Z", "+00:00"))
    except ValueError:
        parsed = None
        for fmt in ("%Y-%b-%d %H:%M", "%Y-%b-%d %H:%M:%S"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        if parsed is None:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _comets(query: str, days: int, limit: int,
            max_dist_au: float, sort: str, fetch: Callable,
            now: float, evidence: str) -> dict:
    start = datetime.fromtimestamp(now, timezone.utc).date()
    end = start + timedelta(days=days)
    qs = urllib.parse.urlencode({
        "date-min": str(start), "date-max": str(end),
        "dist-max": max_dist_au, "kind": "c",
        "fullname": "true",
        "sort": "date" if sort == "date" else "dist",
        "limit": MAX_LIMIT})
    data = fetch(f"https://ssd-api.jpl.nasa.gov/cad.api?{qs}")
    if not isinstance(data, dict):
        raise ValueError("comet rung returned non-object JSON")
    fields = data.get("fields") or []
    needle = query.strip().lower()
    rows = []
    skipped_malformed = 0
    for raw in data.get("data") or []:
        if not isinstance(raw, list) or len(raw) != len(fields):
            skipped_malformed += 1
            continue
        rec = dict(zip(fields, raw))
        dist_au = _to_float(rec.get("dist"))
        dist_min = _to_float(rec.get("dist_min"))
        dist_max = _to_float(rec.get("dist_max"))
        width_au = (round(dist_max - dist_min, 8)
                    if dist_min is not None
                    and dist_max is not None else None)
        fullname = rec.get("fullname")
        fullname = (fullname.strip()
                    if isinstance(fullname, str)
                    and fullname.strip() else None)
        when = _parse_utc(rec.get("cd"))
        row = {
            "designation": rec.get("des"),
            "fullname": fullname,
            "orbit_id": rec.get("orbit_id"),
            "close_approach_utc_raw": rec.get("cd"),
            "close_approach_utc": (
                when.strftime("%Y-%m-%dT%H:%M:%SZ")
                if when else None),
            "julian_date": _to_float(rec.get("jd")),
            "distance_au": dist_au,
            "distance_km": (round(dist_au * AU_KM)
                            if dist_au is not None else None),
            "distance_lunar": (
                round(dist_au * AU_KM / LUNAR_KM, 2)
                if dist_au is not None else None),
            "distance_min_au": dist_min,
            "distance_max_au": dist_max,
            "distance_uncertainty_width_au": width_au,
            "distance_uncertainty_width_km": (
                round(width_au * AU_KM)
                if width_au is not None else None),
            "relative_velocity_km_s": _to_float(
                rec.get("v_rel")),
            "velocity_at_infinity_km_s": _to_float(
                rec.get("v_inf")),
            "timing_sigma_raw": rec.get("t_sigma_f"),
            "absolute_magnitude_h": _to_float(rec.get("h")),
            "diameter_estimate": None,
            "diameter_note": "comet H is a total magnitude; "
                             "the asteroid albedo formula "
                             "does not apply, so no diameter "
                             "is estimated",
            "provenance": _prov("comets", now, evidence),
        }
        if needle and needle not in " ".join(
                str(row[k] or "") for k in
                ("designation", "fullname")).lower():
            continue
        rows.append(row)
    matched = len(rows)
    rows = rows[:limit]
    closest = min(
        (r for r in rows if r["distance_au"] is not None),
        key=lambda r: r["distance_au"], default=None)
    total = _to_float(data.get("total"))
    return {"ok": True, "action": "comets",
            "query": query or None,
            "window": {"start": str(start), "end": str(end),
                       "days": days,
                       "max_dist_au": max_dist_au},
            "sort": sort, "count": len(rows),
            "matched_in_page": matched,
            "total_in_window": total,
            "page_cap": MAX_LIMIT,
            "more_named": bool(
                (total is not None and total > len(rows))
                or matched > len(rows)),
            "zero_results_named": len(rows) == 0,
            "skipped_malformed_rows": skipped_malformed,
            "closest": closest, "approaches": rows,
            "note": "Earth close approaches of comets only "
                    "(kind=c); a close approach is not "
                    "perihelion, and no brightness or "
                    "visibility forecast is derived — a "
                    "distant approach can still be the "
                    "bright one and vice versa; query "
                    "filters the fetched page only; nulls "
                    "are unpublished, never filled",
            "provenance": _prov("comets", now, evidence)}


# Kp -> approximate geomagnetic latitude poleward of which
# aurora is typically seen overhead/nearby. A published-rule
# heuristic table, linearly interpolated; geographic latitude
# stands in for geomagnetic at the observer, named in output.
_KP_AURORA_LAT = ((0.0, 66.0), (1.0, 64.0), (2.0, 62.0),
                  (3.0, 60.0), (4.0, 58.0), (5.0, 55.0),
                  (6.0, 52.0), (7.0, 48.0), (8.0, 44.0),
                  (9.0, 40.0))


def _kp_aurora_latitude(kp: float) -> float:
    if kp <= _KP_AURORA_LAT[0][0]:
        return _KP_AURORA_LAT[0][1]
    for (k0, l0), (k1, l1) in zip(_KP_AURORA_LAT,
                                  _KP_AURORA_LAT[1:]):
        if kp <= k1:
            return round(l0 + (l1 - l0) * (kp - k0)
                         / (k1 - k0), 1)
    return _KP_AURORA_LAT[-1][1]


def _aurora(hours: int, limit: int, lat: float | None,
            lon: float | None, fetch: Callable, now: float,
            evidence: str) -> dict:
    data = fetch("https://services.swpc.noaa.gov/products/"
                 "noaa-planetary-k-index-forecast.json")
    if not isinstance(data, list):
        raise ValueError("aurora rung returned non-array JSON")
    horizon_end = now + hours * 3600.0
    rows = []
    skipped = 0
    latest_block_start = None
    for rec in data:
        if not isinstance(rec, dict):
            skipped += 1
            continue
        when = _parse_utc(rec.get("time_tag"))
        kp = _to_float(rec.get("kp"))
        if when is None or kp is None:
            skipped += 1
            continue
        start_ts = when.timestamp()
        if latest_block_start is None \
                or start_ts > latest_block_start:
            latest_block_start = start_ts
        # 3-hour blocks: keep the block containing now and
        # every block starting inside the horizon. Observed
        # blocks are history, not forecast, and are excluded
        # by the published kind, named in the note.
        if str(rec.get("observed", "")).lower() == "observed":
            continue
        if start_ts + 3 * 3600.0 <= now \
                or start_ts > horizon_end:
            continue
        threshold_lat = _kp_aurora_latitude(kp)
        row: dict[str, Any] = {
            "block_start_utc": when.strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "block_end_utc": (when + timedelta(hours=3)
                              ).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "kp": kp,
            "kind_as_published": rec.get("observed"),
            "noaa_scale_as_published": rec.get("noaa_scale"),
            "g_scale_derived": _g_scale(kp),
            "aurora_heuristic": _aurora_heuristic(kp),
            "typical_aurora_latitude_deg_approx":
                threshold_lat,
            "provenance": _prov("aurora", now, evidence),
        }
        if lat is not None and lon is not None:
            midpoint = when + timedelta(minutes=90)
            sun_elev = _sun_elevation_deg(midpoint, lat, lon)
            margin = round(abs(lat) - threshold_lat, 1)
            dark = sun_elev < -12.0
            if margin >= 0 and dark:
                verdict = ("plausible by the Kp-latitude "
                           "heuristic and dark at block "
                           "midpoint (not a guarantee)")
            elif margin >= -5.0 and sun_elev < -6.0:
                verdict = ("possible low on the poleward "
                           "horizon by the heuristic, "
                           "twilight/dark permitting")
            elif sun_elev >= -6.0:
                verdict = ("not assessable as visible: "
                           "sky too bright at block "
                           "midpoint whatever Kp does")
            else:
                verdict = ("unlikely at this latitude by "
                           "the Kp-latitude heuristic")
            row["observer"] = {
                "latitude": lat, "longitude": lon,
                "abs_latitude_deg": abs(lat),
                "latitude_margin_deg_approx": margin,
                "sun_elevation_at_midpoint_deg_approx":
                    round(sun_elev, 2),
                "darkness_at_midpoint": _darkness(sun_elev),
                "verdict_heuristic": verdict,
            }
        rows.append(row)
    if latest_block_start is not None \
            and latest_block_start + 3 * 3600.0 <= now:
        raise ValueError(
            "Kp forecast rung is stale: latest block starts "
            + datetime.fromtimestamp(
                latest_block_start, timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ")
            + ", before now; refusing to present it as a "
              "forecast")
    rows.sort(key=lambda r: r["block_start_utc"])
    matched = len(rows)
    rows = rows[:limit]
    peak = max(rows, key=lambda r: r["kp"], default=None)
    dark_rows = [r for r in rows
                 if r.get("observer", {}).get(
                     "sun_elevation_at_midpoint_deg_approx",
                     0.0) < -12.0]
    best = (max(dark_rows, key=lambda r: r["kp"])
            if dark_rows else peak)
    return {"ok": True, "action": "aurora",
            "horizon_hours": hours,
            "observer": ({"latitude": lat, "longitude": lon}
                         if lat is not None else None),
            "count": len(rows), "matched_in_horizon": matched,
            "more_named": matched > len(rows),
            "zero_results_named": len(rows) == 0,
            "skipped_malformed_rows": skipped,
            "peak_kp_block": peak,
            "best_block": best,
            "best_block_basis": (
                "highest Kp among blocks dark at the "
                "observer (Sun below -12 deg at midpoint)"
                if dark_rows else
                "highest Kp in horizon (no observer point, "
                "or no dark block in horizon)"),
            "storm_blocks_kp_ge_5": sum(
                1 for r in rows if r["kp"] >= 5.0),
            "blocks": rows,
            "note": "Kp forecast blocks are 3-hour planetary "
                    "values as published; observed blocks "
                    "are excluded; the Kp-to-latitude rule "
                    "is a heuristic and geographic latitude "
                    "stands in for geomagnetic latitude "
                    "(the offset can be several degrees); "
                    "cloud, Moon phase, light pollution "
                    "and local horizon are not assessed; "
                    "aurora is never guaranteed by Kp alone",
            "provenance": _prov("aurora", now, evidence)}


_ALERT_CLASSES = ("ALERT", "WARNING", "WATCH", "SUMMARY",
                  "EXTENDED WARNING", "CONTINUED ALERT",
                  "CONTINUED WARNING", "CONTINUED WATCH")
_ALERT_FILTERS = ("", "alert", "warning", "watch", "summary",
                  "g", "r", "s")


def _alert_field(lines: list, label: str) -> str | None:
    prefix = label.lower() + ":"
    for line in lines:
        if line.lower().startswith(prefix):
            value = line[len(prefix):].strip()
            return value or None
    return None


def _space_weather_alerts(query: str, days: int, limit: int,
                          fetch: Callable, now: float,
                          evidence: str) -> dict:
    data = fetch("https://services.swpc.noaa.gov/products/"
                 "alerts.json")
    if not isinstance(data, list):
        raise ValueError("alerts rung returned non-array JSON")
    cutoff = now - days * 86400.0
    rows = []
    skipped_malformed = 0
    outside_window = 0
    for rec in data:
        if not isinstance(rec, dict) \
                or not isinstance(rec.get("message"), str):
            skipped_malformed += 1
            continue
        issued = _parse_utc(rec.get("issue_datetime"))
        if issued is not None \
                and issued.timestamp() < cutoff:
            outside_window += 1
            continue
        lines = [ln.strip() for ln in
                 rec["message"].replace("\r", "").splitlines()
                 if ln.strip()]
        headline = next(
            (ln for ln in lines
             if "Space Weather Message Code" not in ln
             and not ln.startswith("Serial Number")
             and not ln.startswith("Issue Time")), "")
        message_class = None
        continued = False
        for candidate in _ALERT_CLASSES:
            if headline.upper().startswith(candidate + ":"):
                message_class = candidate.title()
                continued = candidate.startswith("CONTINUED")
                break
        scale_match = re.search(
            r"\b([GRS][1-5])\b",
            " ".join(lines))
        continuation = _alert_field(
            lines, "Continuation of Serial Number")
        serial = _alert_field(lines, "Serial Number")
        row = {
            "product_id": rec.get("product_id"),
            "message_code": _alert_field(
                lines, "Space Weather Message Code"),
            "serial_number": serial,
            "continuation_of_serial": continuation,
            "continued": continued,
            "message_class": message_class,
            "headline": headline[:240],
            "headline_truncated_named": len(headline) > 240,
            "noaa_scale": (scale_match.group(1)
                           if scale_match else None),
            "issue_datetime_utc_raw":
                rec.get("issue_datetime"),
            "issue_datetime_utc": (
                issued.strftime("%Y-%m-%dT%H:%M:%SZ")
                if issued else None),
            "age_hours_approx": (
                round((now - issued.timestamp()) / 3600.0, 2)
                if issued else None),
            "valid_from_raw": _alert_field(lines, "Valid From"),
            "valid_to_raw": _alert_field(lines, "Valid To"),
            "begin_time_raw": _alert_field(lines, "Begin Time"),
            "threshold_reached_raw": _alert_field(
                lines, "Threshold Reached"),
            "synoptic_period_raw": _alert_field(
                lines, "Synoptic Period"),
            "active_warning_raw": _alert_field(
                lines, "Active Warning"),
            "provenance": _prov("space_weather_alerts", now,
                                evidence),
        }
        if query:
            if query in ("g", "r", "s"):
                if not (row["noaa_scale"] or "").lower(
                ).startswith(query):
                    continue
            elif query not in (row["message_class"]
                               or "").lower():
                continue
        rows.append(row)
    rows.sort(key=lambda r: r["issue_datetime_utc"] or "",
              reverse=True)
    matched = len(rows)
    by_class: dict[str, int] = {}
    by_scale: dict[str, int] = {}
    for row in rows:
        key = row["message_class"] or "unclassified"
        by_class[key] = by_class.get(key, 0) + 1
        if row["noaa_scale"]:
            by_scale[row["noaa_scale"]] = (
                by_scale.get(row["noaa_scale"], 0) + 1)
    active_warnings = sum(
        1 for r in rows
        if (r["active_warning_raw"] or "").upper() == "YES")
    rows = rows[:limit]
    return {"ok": True, "action": "space_weather_alerts",
            "query": query or None, "window_days": days,
            "count": len(rows), "matched_in_window": matched,
            "total_in_rung": len(data),
            "outside_window_named": outside_window,
            "more_named": matched > len(rows),
            "zero_results_named": len(rows) == 0,
            "skipped_malformed_rows": skipped_malformed,
            "counts_by_class": by_class,
            "counts_by_noaa_scale": by_scale,
            "active_warning_yes_count": active_warnings,
            "alerts": rows,
            "note": "issued SWPC messages as published, "
                    "newest first; an alert in the window "
                    "is not a guarantee the condition is "
                    "still active — validity fields are "
                    "raw as published and null where the "
                    "message does not state them; query "
                    "filters class (alert|warning|watch|"
                    "summary) or NOAA scale family (g|r|s)",
            "provenance": _prov("space_weather_alerts", now,
                                evidence)}


def _launch_windows(query: str, limit: int, fetch: Callable,
                    now: float, evidence: str) -> dict:
    qs = urllib.parse.urlencode(
        {"limit": MAX_LIMIT, "mode": "detailed",
         "ordering": "net"})
    data = fetch("https://ll.thespacedevs.com/2.2.0/launch/"
                 f"upcoming/?{qs}")
    if not isinstance(data, dict) \
            or not isinstance(data.get("results"), list):
        raise ValueError("launch windows rung returned no "
                         "results list")
    needle = query.strip().lower()
    rows = []
    skipped_nameless = 0
    for item in data["results"]:
        if not isinstance(item, dict) or not item.get("name"):
            skipped_nameless += 1
            continue
        net = _parse_utc(item.get("net"))
        win_start = _parse_utc(item.get("window_start"))
        win_end = _parse_utc(item.get("window_end"))
        duration_minutes = None
        if win_start and win_end \
                and win_end >= win_start:
            duration_minutes = round(
                (win_end - win_start).total_seconds() / 60.0,
                2)
        if win_start and win_end:
            if win_start.timestamp() <= now \
                    <= win_end.timestamp():
                window_state = "open_now_as_published"
            elif now < win_start.timestamp():
                window_state = "upcoming"
            else:
                window_state = "closed_as_published"
        else:
            window_state = "unknown_unpublished_window"
        precision = _name_of(item.get("net_precision"))
        provider = _name_of(
            item.get("launch_service_provider")) \
            or item.get("lsp_name")
        pad_name = _name_of(item.get("pad")) \
            or (item.get("pad")
                if isinstance(item.get("pad"), str) else None)
        location = _nested(item, "pad", "location", "name") \
            or (item.get("location")
                if isinstance(item.get("location"), str)
                else None)
        rocket = _nested(item, "rocket", "configuration",
                         "full_name") or _nested(
                             item, "rocket", "configuration",
                             "name")
        weather = item.get("weather_concerns")
        row = {
            "id": item.get("id"),
            "name": item.get("name"),
            "net_utc": item.get("net"),
            "countdown_seconds": (
                int(net.timestamp() - now) if net else None),
            "net_precision": precision,
            "precision_note": (
                "NET precision is coarser than a minute; "
                "do not read the countdown or window as "
                "exact to the second"
                if (precision or "").lower() not in
                ("second", "minute") else None),
            "status": _name_of(item.get("status")),
            "provider": provider,
            "rocket": rocket,
            "mission": _nested(item, "mission", "name")
                       or (item.get("mission")
                           if isinstance(item.get("mission"),
                                         str) else None),
            "mission_type": _nested(item, "mission", "type")
                            or item.get("mission_type"),
            "orbit": _nested(item, "mission", "orbit",
                             "name") or item.get("orbit"),
            "pad": pad_name,
            "pad_latitude": _to_float(
                _nested(item, "pad", "latitude")),
            "pad_longitude": _to_float(
                _nested(item, "pad", "longitude")),
            "location": location,
            "country_code": _nested(
                item, "pad", "location", "country_code"),
            "window_start_utc": item.get("window_start"),
            "window_end_utc": item.get("window_end"),
            "window_duration_minutes": duration_minutes,
            "instantaneous_window": (
                duration_minutes == 0.0
                if duration_minutes is not None else None),
            "window_state": window_state,
            "seconds_to_window_start": (
                int(win_start.timestamp() - now)
                if win_start else None),
            "seconds_to_window_end": (
                int(win_end.timestamp() - now)
                if win_end else None),
            "net_inside_window": (
                bool(win_start <= net <= win_end)
                if net and win_start and win_end else None),
            "probability_percent": _to_float(
                item.get("probability")),
            "weather_concerns": _truncated(weather, 300),
            "hold_reason": (item.get("holdreason")
                            or None),
            "fail_reason": (item.get("failreason")
                            or None),
            "in_hold": item.get("inhold"),
            "tbd_time": item.get("tbdtime"),
            "tbd_date": item.get("tbddate"),
            "provenance": _prov("launch_windows", now,
                                evidence),
        }
        if needle and needle not in " ".join(
                str(row[k] or "") for k in
                ("name", "provider", "pad", "location",
                 "rocket", "mission")).lower():
            continue
        rows.append(row)
    matched = len(rows)
    rows = rows[:limit]
    total = data.get("count")
    upcoming_starts = [
        r for r in rows
        if r["seconds_to_window_start"] is not None
        and r["seconds_to_window_start"] > 0]
    return {"ok": True, "action": "launch_windows",
            "query": query or None,
            "count": len(rows), "matched_in_page": matched,
            "total_upcoming_as_published": total,
            "page_cap": MAX_LIMIT,
            "more_named": bool(
                (isinstance(total, int)
                 and total > len(rows))
                or matched > len(rows)),
            "zero_results_named": len(rows) == 0,
            "skipped_nameless_rows": skipped_nameless,
            "open_now_count": sum(
                1 for r in rows
                if r["window_state"]
                == "open_now_as_published"),
            "instantaneous_count": sum(
                1 for r in rows
                if r["instantaneous_window"]),
            "with_probability_count": sum(
                1 for r in rows
                if r["probability_percent"] is not None),
            "with_weather_concerns_count": sum(
                1 for r in rows
                if r["weather_concerns"] is not None),
            "next_window": (min(
                upcoming_starts,
                key=lambda r: r["seconds_to_window_start"])
                if upcoming_starts else None),
            "windows": rows,
            "note": "detailed-mode upcoming page only "
                    "(page cap named); probability and "
                    "weather_concerns are as published by "
                    "the rung, not a local forecast model; "
                    "empty hold/fail reasons are normalised "
                    "to null; nulls are unpublished, never "
                    "filled; query filters the fetched "
                    "page only",
            "provenance": _prov("launch_windows", now,
                                evidence)}



# ------------------------------------------------- successor 7 actions

_STATION_PASS_OBJECTS = (("iss", 25544), ("tiangong", 48274),
                         ("hubble", 20580))
_SOLAR_WIND_FIELDS = ("time_tag", "speed", "density",
                      "temperature", "bx", "by", "bz", "bt",
                      "propagated_time_tag")


def _asteroid_detail(query: str, fetch: Callable, now: float,
                     evidence: str) -> dict:
    qs = urllib.parse.urlencode(
        {"sstr": query, "full-prec": "true",
         "phys-par": "true"})
    data = fetch(f"https://ssd-api.jpl.nasa.gov/sbdb.api?{qs}")
    if not isinstance(data, dict):
        raise ValueError("SBDB rung returned non-object JSON")
    obj = data.get("object")
    if not isinstance(obj, dict) or not obj.get("des"):
        # SBDB answers an ambiguous/unknown search with a
        # candidate list or an error body; name it, never
        # pick a candidate silently.
        candidates = data.get("list") or []
        names = [c.get("name") for c in candidates
                 if isinstance(c, dict)][:10]
        raise ValueError(
            "SBDB rung resolved no single object for "
            f"{query!r}; candidates as published: {names}")
    orbit = data.get("orbit") or {}
    elements = {}
    for row in orbit.get("elements") or []:
        if isinstance(row, dict) and row.get("name"):
            elements[row["name"]] = {
                "value": _to_float(row.get("value")),
                "sigma": _to_float(row.get("sigma")),
                "units": row.get("units"),
                "title": row.get("title"),
                "provenance": _prov("asteroid_detail", now,
                                    evidence)}
    phys = {}
    for row in data.get("phys_par") or []:
        if isinstance(row, dict) and row.get("name"):
            phys[row["name"]] = {
                "value": _to_float(row.get("value")),
                "sigma": _to_float(row.get("sigma")),
                "units": row.get("units"),
                "title": row.get("title"),
                "provenance": _prov("asteroid_detail", now,
                                    evidence)}
    orbit_class = obj.get("orbit_class") or {}
    h_mag = (phys.get("H") or {}).get("value")
    diameter = (phys.get("diameter") or {}).get("value")
    return {
        "ok": True, "action": "asteroid_detail",
        "query": query,
        "designation": obj.get("des"),
        "fullname": obj.get("fullname"),
        "shortname": obj.get("shortname"),
        "kind": obj.get("kind"),
        "prefix": obj.get("prefix"),
        "spkid": obj.get("spkid"),
        "orbit_id": obj.get("orbit_id"),
        "neo": obj.get("neo"), "pha": obj.get("pha"),
        "orbit_class_code": orbit_class.get("code"),
        "orbit_class_name": orbit_class.get("name"),
        "moid_au": _to_float(orbit.get("moid")),
        "moid_lunar": (
            round(_to_float(orbit.get("moid")) * AU_KM
                  / LUNAR_KM, 2)
            if _to_float(orbit.get("moid")) is not None
            else None),
        "elements": elements,
        "physical_parameters": phys,
        "absolute_magnitude_h": h_mag,
        "diameter_km_as_published": diameter,
        "diameter_note": (
            "diameter is the rung's published value with its "
            "sigma, not derived here from H and an assumed "
            "albedo" if diameter is not None else
            "no diameter published by the rung; none derived "
            "from H with an assumed albedo"),
        "orbit_epoch_jd": _to_float(orbit.get("epoch")),
        "first_observation": orbit.get("first_obs"),
        "last_observation": orbit.get("last_obs"),
        "note": "SBDB object record as published; MOID is a "
                "minimum orbit intersection distance, not a "
                "predicted close approach (use neo for dated "
                "approaches); nulls are unpublished, never "
                "filled; PHA/NEO flags are the rung's "
                "classification, not a hazard verdict here",
        "provenance": _prov("asteroid_detail", now, evidence)}


def _solar_wind_detail(hours: int, limit: int, fetch: Callable,
                       now: float, evidence: str) -> dict:
    data = fetch(
        "https://services.swpc.noaa.gov/products/geospace/"
        "propagated-solar-wind-1-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "propagated solar wind rung returned no series")
    header = data[0]
    if not isinstance(header, list) or not set(
            _SOLAR_WIND_FIELDS) <= set(header):
        raise ValueError(
            "propagated solar wind rung header changed: "
            f"{header!r}")
    idx = {name: header.index(name)
           for name in _SOLAR_WIND_FIELDS}
    cutoff = now - hours * 3600
    rows = []
    skipped_malformed = 0
    for raw in data[1:]:
        if not isinstance(raw, list) \
                or len(raw) != len(header):
            skipped_malformed += 1
            continue
        when = _parse_utc(raw[idx["time_tag"]])
        if when is None:
            skipped_malformed += 1
            continue
        if when.timestamp() < cutoff:
            continue
        bz = _to_float(raw[idx["bz"]])
        rows.append({
            "time_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "speed_km_s": _to_float(raw[idx["speed"]]),
            "density_per_cm3": _to_float(raw[idx["density"]]),
            "temperature_k": _to_float(
                raw[idx["temperature"]]),
            "bx_nt": _to_float(raw[idx["bx"]]),
            "by_nt": _to_float(raw[idx["by"]]),
            "bz_nt": bz,
            "bt_nt": _to_float(raw[idx["bt"]]),
            "bz_southward": (bz < 0 if bz is not None
                             else None),
            "propagated_time_utc_raw":
                raw[idx["propagated_time_tag"]],
            "provenance": _prov("solar_wind_detail", now,
                                evidence)})
    rows.sort(key=lambda r: r["time_utc"])
    matched = len(rows)
    latest = rows[-1] if rows else None
    speeds = [r["speed_km_s"] for r in rows
              if r["speed_km_s"] is not None]
    bzs = [r["bz_nt"] for r in rows if r["bz_nt"] is not None]
    southward = [r for r in rows if r["bz_southward"]]
    # Evenly stride the page so limit bounds the payload
    # without hiding the window shape; latest always kept.
    page = rows
    if matched > limit:
        stride = matched / float(limit)
        page = [rows[int(i * stride)] for i in range(limit)]
        if page[-1] is not latest:
            page[-1] = latest
    return {
        "ok": True, "action": "solar_wind_detail",
        "window_hours": hours, "count": len(page),
        "matched_in_window": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "latest": latest,
        "speed_km_s_min": min(speeds) if speeds else None,
        "speed_km_s_max": max(speeds) if speeds else None,
        "bz_nt_min": min(bzs) if bzs else None,
        "southward_bz_samples": len(southward),
        "samples": page,
        "note": "L1 measurements propagated to Earth by "
                "SWPC as published (propagated_time is the "
                "rung's estimate, not observed arrival); "
                "southward Bz favours geomagnetic coupling "
                "but no storm forecast is derived here; "
                "nulls are unpublished, never filled",
        "provenance": _prov("solar_wind_detail", now,
                            evidence)}


def _station_passes(lat: float, lon: float, hours: int,
                    min_elevation: float, fetch: Callable,
                    now: float, evidence: str) -> dict:
    stations = []
    failed = {}
    upcoming = []
    for name, norad_id in _STATION_PASS_OBJECTS:
        try:
            if name == "iss":
                out = _iss(lat, lon, hours, min_elevation,
                           fetch, now, evidence)
            else:
                out = _satellite(norad_id, name, lat, lon,
                                 hours, min_elevation, fetch,
                                 now, evidence)
        except Exception as exc:  # noqa: BLE001 - named lane
            failed[name] = str(exc)[:300]
            continue
        passes = out.get("passes") or []
        stations.append({
            "station": name, "norad_id": norad_id,
            "object": out.get("satellite") or name,
            "mode": out.get("mode"),
            "passes": passes,
            "pass_count": len(passes),
            "zero_passes_named": len(passes) == 0,
            "passes_note": out.get("passes_note"),
            "provenance": _prov("station_passes", now,
                                evidence)})
        for row in passes:
            upcoming.append({"station": name, **row})
    if not stations:
        raise ValueError(
            "station_passes: every station lane failed: "
            + "; ".join(f"{k}: {v}"
                        for k, v in failed.items()))
    upcoming.sort(key=lambda r: r["rise_utc"])
    return {
        "ok": True, "action": "station_passes",
        "observer": {"latitude": lat, "longitude": lon},
        "window_hours": hours,
        "min_elevation_deg": min_elevation,
        "stations": stations,
        "stations_failed": failed,
        "next_pass": upcoming[0] if upcoming else None,
        "total_passes": len(upcoming),
        "zero_passes_named": len(upcoming) == 0,
        "note": "geometric elevation passes from GP mean "
                "elements (Kepler/J2, not SGP4) for ISS, "
                "Tiangong and Hubble; daylight/twilight "
                "visibility not assessed, so a geometric "
                "pass is not a visible-pass promise; a "
                "failed station lane is named, never faked "
                "from another object",
        "provenance": _prov("station_passes", now, evidence)}


# ------------------------------------------------- successor 8 actions

def _close_approach_detail(query: str, days: int, limit: int,
                           max_dist_au: float, sort: str,
                           fetch: Callable, now: float,
                           evidence: str) -> dict:
    start = datetime.fromtimestamp(now, timezone.utc).date()
    end = start + timedelta(days=days)
    qs = urllib.parse.urlencode({
        "des": query, "date-min": str(start),
        "date-max": str(end), "dist-max": max_dist_au,
        "sort": "date" if sort == "date" else "dist",
        "limit": limit, "fullname": "true"})
    data = fetch(f"https://ssd-api.jpl.nasa.gov/cad.api?{qs}")
    if not isinstance(data, dict):
        raise ValueError(
            "close-approach rung returned non-object JSON")
    fields = data.get("fields") or []
    rows = []
    skipped_malformed = 0
    for raw in data.get("data") or []:
        if not isinstance(raw, list) \
                or len(raw) != len(fields):
            skipped_malformed += 1
            continue
        rec = dict(zip(fields, raw))
        dist_au = _to_float(rec.get("dist"))
        dist_min = _to_float(rec.get("dist_min"))
        dist_max = _to_float(rec.get("dist_max"))
        when = _parse_utc(rec.get("cd"))
        rows.append({
            "designation": rec.get("des"),
            "fullname": (str(rec["fullname"]).strip()
                         if rec.get("fullname") else None),
            "orbit_id": rec.get("orbit_id"),
            "close_approach_utc": (
                when.strftime("%Y-%m-%dT%H:%M:%SZ")
                if when is not None else None),
            "close_approach_raw": rec.get("cd"),
            "julian_date": _to_float(rec.get("jd")),
            "distance_au": dist_au,
            "distance_km": (round(dist_au * AU_KM)
                            if dist_au is not None else None),
            "distance_lunar": (
                round(dist_au * AU_KM / LUNAR_KM, 2)
                if dist_au is not None else None),
            "distance_min_au": dist_min,
            "distance_max_au": dist_max,
            "distance_uncertainty_width_au": (
                round(dist_max - dist_min, 10)
                if dist_min is not None
                and dist_max is not None else None),
            "relative_velocity_km_s": _to_float(
                rec.get("v_rel")),
            "infinity_velocity_km_s": _to_float(
                rec.get("v_inf")),
            "timing_sigma_raw": rec.get("t_sigma_f"),
            "absolute_magnitude_h": _to_float(rec.get("h")),
            "diameter_estimate": _diameter_estimate_km(
                _to_float(rec.get("h"))),
            "provenance": _prov("close_approach_detail", now,
                                evidence),
        })
    rows = rows[:limit]
    closest = min(
        (r for r in rows if r["distance_au"] is not None),
        key=lambda r: r["distance_au"], default=None)
    upcoming = [r for r in rows
                if r["close_approach_utc"] is not None
                and _parse_utc(r["close_approach_raw"])
                is not None
                and _parse_utc(
                    r["close_approach_raw"]).timestamp() >= now]
    next_row = min(
        upcoming, key=lambda r: r["close_approach_utc"],
        default=None)
    return {
        "ok": True, "action": "close_approach_detail",
        "query": query,
        "window": {"start": str(start), "end": str(end),
                   "days": days,
                   "max_dist_au": max_dist_au},
        "sort": sort, "count": len(rows),
        "total_in_window": _to_float(data.get("total")),
        "zero_results_named": len(rows) == 0,
        "skipped_malformed_rows": skipped_malformed,
        "closest": closest, "next": next_row,
        "approaches": rows,
        "note": "dated close approaches for this "
                "designation as published by SBDB; "
                "distance min/max is the published "
                "uncertainty bracket, timing sigma as "
                "published; diameter is only the labelled "
                "H/albedo-bracket estimate, never a "
                "measurement; a close approach is not an "
                "impact prediction and PHA status is not "
                "derived here (use asteroid_detail)",
        "provenance": _prov("close_approach_detail", now,
                            evidence)}


_FLARE_CLASSES = (("X", 1e-4), ("M", 1e-5), ("C", 1e-6),
                  ("B", 1e-7), ("A", 1e-8))


def _flare_class(flux: float | None) -> str | None:
    if flux is None or flux <= 0:
        return None
    for letter, threshold in _FLARE_CLASSES:
        if flux >= threshold:
            return f"{letter}{flux / threshold:.1f}"
    return f"A{flux / 1e-8:.1f}"


def _flare_activity(hours: int, limit: int, fetch: Callable,
                    now: float, evidence: str) -> dict:
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "xrays-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError("GOES X-ray rung returned no series")
    cutoff = now - hours * 3600
    rows = []
    skipped_malformed = 0
    other_band = 0
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        if raw.get("energy") != "0.1-0.8nm":
            other_band += 1
            continue
        when = _parse_utc(raw.get("time_tag"))
        flux = _to_float(raw.get("flux"))
        if when is None or flux is None:
            skipped_malformed += 1
            continue
        if when.timestamp() < cutoff:
            continue
        rows.append({
            "time_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "satellite": raw.get("satellite"),
            "energy_band": raw.get("energy"),
            "flux_w_m2": flux,
            "observed_flux_w_m2": _to_float(
                raw.get("observed_flux")),
            "flare_class_derived": _flare_class(flux),
            "provenance": _prov("flare_activity", now,
                                evidence)})
    rows.sort(key=lambda r: r["time_utc"])
    matched = len(rows)
    latest = rows[-1] if rows else None
    peak = max(rows, key=lambda r: r["flux_w_m2"],
               default=None)
    page = rows
    if matched > limit:
        stride = matched / float(limit)
        page = [rows[int(i * stride)] for i in range(limit)]
        if page[-1] is not latest:
            page[-1] = latest
    return {
        "ok": True, "action": "flare_activity",
        "window_hours": hours, "count": len(page),
        "matched_in_window": matched, "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "other_energy_band_rows": other_band,
        "latest": latest, "peak": peak,
        "samples_at_or_above_c_class": sum(
            1 for r in rows if r["flux_w_m2"] >= 1e-6),
        "samples_at_or_above_m_class": sum(
            1 for r in rows if r["flux_w_m2"] >= 1e-5),
        "samples": page,
        "note": "GOES long-channel (0.1-0.8nm) X-ray flux "
                "as published; flare class is derived "
                "here from the standard flux thresholds "
                "(A>=1e-8, B>=1e-7, C>=1e-6, M>=1e-5, "
                "X>=1e-4 W/m2) and labelled derived; "
                "this is measured flux, not a flare-"
                "event catalog, and no radio-blackout "
                "or geomagnetic forecast is derived",
        "provenance": _prov("flare_activity", now, evidence)}


_SAT_SEARCH_RE = re.compile(r"^[A-Za-z0-9 .\-]+$")


def _satellite_search(query: str, limit: int,
                      fetch: Callable, now: float,
                      evidence: str) -> dict:
    if not _SAT_SEARCH_RE.match(query):
        return _bad("satellite_search query may contain "
                    "only letters, digits, space, '.', '-'")
    qs = urllib.parse.urlencode(
        {"NAME": query, "FORMAT": "json"})
    data = fetch(
        f"https://celestrak.org/NORAD/elements/gp.php?{qs}")
    if not isinstance(data, list):
        raise ValueError(
            "elements search rung returned non-array JSON")
    when = datetime.fromtimestamp(now, timezone.utc)
    rows = []
    skipped_invalid = 0
    for raw in data:
        try:
            elements = _validate_elements(raw)
            state = _elements_state(elements, when)
        except Exception:  # noqa: BLE001 - counted, named
            skipped_invalid += 1
            continue
        ecc = float(elements["ECCENTRICITY"])
        semi_major = state["semi_major_km"]
        rows.append({
            "satellite": elements.get("OBJECT_NAME"),
            "object_id": elements.get("OBJECT_ID"),
            "norad_id": elements.get("NORAD_CAT_ID"),
            "elements_epoch_utc": state["epoch"].strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "elements_age_hours": round(
                (when - state["epoch"]).total_seconds()
                / 3600.0, 2),
            "period_minutes": round(
                state["period_minutes"], 2),
            "inclination_deg": _to_float(
                elements["INCLINATION"]),
            "eccentricity": ecc,
            "perigee_altitude_km": round(
                semi_major * (1 - ecc) - EARTH_RADIUS_KM, 2),
            "apogee_altitude_km": round(
                semi_major * (1 + ecc) - EARTH_RADIUS_KM, 2),
            "orbital_regime": _orbital_regime(
                state["period_minutes"], ecc,
                semi_major - EARTH_RADIUS_KM),
            "classification_type": elements.get(
                "CLASSIFICATION_TYPE"),
            "provenance": _prov("satellite_search", now,
                                evidence)})
    matched = len(rows)
    page = rows[:limit]
    return {
        "ok": True, "action": "satellite_search",
        "query": query, "count": len(page),
        "matched": matched, "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_invalid_rows": skipped_invalid,
        "satellites": page,
        "note": "CelesTrak GP mean elements matching the "
                "name search as published; period, "
                "perigee/apogee and regime are derived "
                "locally from mean motion/eccentricity "
                "(labelled derivation, not SGP4); use "
                "satellite with a NORAD id for position "
                "and passes; a broad search exceeding "
                "the 1MB rung cap fails named at the rung",
        "provenance": _prov("satellite_search", now,
                            evidence)}


_PROTON_ENERGIES = (">=1 MeV", ">=5 MeV", ">=10 MeV",
                    ">=30 MeV", ">=50 MeV", ">=60 MeV",
                    ">=100 MeV", ">=500 MeV")
_S_SCALE = (("S5", 100000.0), ("S4", 10000.0),
            ("S3", 1000.0), ("S2", 100.0), ("S1", 10.0))


def _s_scale_derived(flux_10mev: float | None) -> str | None:
    """NOAA S-scale from >=10 MeV flux; labelled derived.

    Thresholds are the published NOAA space-weather scale
    definition (S1 >= 10 pfu ... S5 >= 100,000 pfu); below
    S1 is named ``below_S1``, never an official scale value
    claimed from SWPC itself.
    """
    if flux_10mev is None:
        return None
    for label, threshold in _S_SCALE:
        if flux_10mev >= threshold:
            return label
    return "below_S1"


def _proton_flux(query: str, hours: int, limit: int,
                 fetch: Callable, now: float,
                 evidence: str) -> dict:
    energy = query.strip() or ">=10 MeV"
    if energy not in _PROTON_ENERGIES:
        return _bad(
            "proton_flux query must be one of "
            f"{list(_PROTON_ENERGIES)}, got {query!r}")
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "integral-protons-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "GOES proton rung returned no series")
    cutoff = now - hours * 3600
    rows = []
    skipped_malformed = 0
    other_band = 0
    latest_10mev = None
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        when = _parse_utc(raw.get("time_tag"))
        flux = _to_float(raw.get("flux"))
        if when is None or flux is None:
            if raw.get("energy") == energy:
                skipped_malformed += 1
            else:
                other_band += 1
            continue
        if when.timestamp() < cutoff:
            continue
        if raw.get("energy") == ">=10 MeV":
            if latest_10mev is None or \
                    when > latest_10mev[0]:
                latest_10mev = (when, flux)
        if raw.get("energy") != energy:
            other_band += 1
            continue
        rows.append({
            "time_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "satellite": raw.get("satellite"),
            "energy_band": raw.get("energy"),
            "flux_pfu": flux,
            "provenance": _prov("proton_flux", now,
                                evidence)})
    rows.sort(key=lambda r: r["time_utc"])
    matched = len(rows)
    latest = rows[-1] if rows else None
    peak = max(rows, key=lambda r: r["flux_pfu"],
               default=None)
    page = rows
    if matched > limit:
        stride = matched / float(limit)
        page = [rows[int(i * stride)] for i in range(limit)]
        if page[-1] is not latest:
            page[-1] = latest
    return {
        "ok": True, "action": "proton_flux",
        "energy_band": energy, "window_hours": hours,
        "count": len(page), "matched_in_window": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "other_energy_band_rows": other_band,
        "latest": latest, "peak": peak,
        "latest_10mev_flux_pfu": (
            latest_10mev[1] if latest_10mev else None),
        "s_scale_derived": _s_scale_derived(
            latest_10mev[1] if latest_10mev else None),
        "samples_at_or_above_s1_threshold": sum(
            1 for r in rows if energy == ">=10 MeV"
            and r["flux_pfu"] >= 10.0),
        "samples": page,
        "note": "GOES integral proton flux as published "
                "for the selected energy band; the NOAA "
                "S-scale is derived here from the latest "
                ">=10 MeV flux at the published thresholds "
                "(S1>=10, S2>=100, S3>=1000, S4>=10000, "
                "S5>=100000 pfu) and labelled derived, "
                "below_S1 is not an official scale value; "
                "measured flux only, no radiation-storm "
                "forecast is derived",
        "provenance": _prov("proton_flux", now, evidence)}


def _solar_regions(query: str, limit: int, sort: str,
                   fetch: Callable, now: float,
                   evidence: str) -> dict:
    data = fetch(
        "https://services.swpc.noaa.gov/json/"
        "solar_regions.json")
    if not isinstance(data, list):
        raise ValueError(
            "solar regions rung returned non-array JSON")
    dated = [r for r in data if isinstance(r, dict)
             and isinstance(r.get("observed_date"), str)
             and r["observed_date"]]
    skipped_malformed = len(data) - len(dated)
    latest_date = max(
        (r["observed_date"] for r in dated), default=None)
    rows = []
    for raw in dated:
        if raw["observed_date"] != latest_date:
            continue
        region = raw.get("region")
        if isinstance(region, bool) or \
                not isinstance(region, int):
            skipped_malformed += 1
            continue
        rows.append({
            "region": region,
            "observed_date": raw["observed_date"],
            "location": raw.get("location"),
            "latitude_deg": _to_float(raw.get("latitude")),
            "longitude_deg": _to_float(raw.get("longitude")),
            "carrington_longitude_deg": _to_float(
                raw.get("carrington_longitude")),
            "area_millionths": _to_float(raw.get("area")),
            "spot_class": raw.get("spot_class"),
            "extent_deg": _to_float(raw.get("extent")),
            "number_spots": _to_float(
                raw.get("number_spots")),
            "mag_class": raw.get("mag_class"),
            "c_xray_events": _to_float(
                raw.get("c_xray_events")),
            "m_xray_events": _to_float(
                raw.get("m_xray_events")),
            "x_xray_events": _to_float(
                raw.get("x_xray_events")),
            "c_flare_probability_pct": _to_float(
                raw.get("c_flare_probability")),
            "m_flare_probability_pct": _to_float(
                raw.get("m_flare_probability")),
            "x_flare_probability_pct": _to_float(
                raw.get("x_flare_probability")),
            "proton_probability_pct": _to_float(
                raw.get("proton_probability")),
            "first_date": raw.get("first_date"),
            "provenance": _prov("solar_regions", now,
                                evidence)})
    matched_all = len(rows)
    if query.strip():
        needle = query.strip().lower()
        rows = [r for r in rows if needle in " ".join(
            str(r[k]).lower() for k in
            ("region", "location", "spot_class",
             "mag_class") if r.get(k) is not None)]
    if sort == "area":
        rows.sort(key=lambda r: (
            -(r["area_millionths"] or 0), r["region"]))
    elif sort == "spots":
        rows.sort(key=lambda r: (
            -(r["number_spots"] or 0), r["region"]))
    else:
        rows.sort(key=lambda r: r["region"])
    matched = len(rows)
    page = rows[:limit]
    largest = max(
        (r for r in rows
         if r["area_millionths"] is not None),
        key=lambda r: r["area_millionths"], default=None)
    return {
        "ok": True, "action": "solar_regions",
        "query": query.strip() or None, "sort": sort,
        "observed_date": latest_date,
        "count": len(page), "matched": matched,
        "regions_on_latest_date": matched_all,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "total_area_millionths": sum(
            r["area_millionths"] or 0 for r in rows),
        "total_spots": sum(
            r["number_spots"] or 0 for r in rows),
        "regions_with_m_or_x_events": sum(
            1 for r in rows
            if (r["m_xray_events"] or 0) > 0
            or (r["x_xray_events"] or 0) > 0),
        "largest_by_area": largest,
        "regions": page,
        "note": "active regions for the latest observed "
                "date present in the SWPC product, values "
                "as published (null classes stay null, "
                "never invented); area is millionths of "
                "the solar hemisphere as published; "
                "flare probabilities are SWPC's published "
                "percentages, not a forecast derived here",
        "provenance": _prov("solar_regions", now,
                            evidence)}


_SATELLITE_GROUPS = frozenset({
    "stations", "weather", "noaa", "goes", "resource",
    "sarsat", "dmc", "tdrss", "argos", "planet", "spire",
    "geo", "intelsat", "ses", "iridium", "oneweb", "gnss",
    "gps-ops", "galileo", "beidou", "sbas", "science",
    "geodetic", "engineering", "education", "military",
    "radar", "cubesat", "other"})


def _satellite_group(query: str, limit: int,
                     fetch: Callable, now: float,
                     evidence: str) -> dict:
    group = query.strip().lower().replace("_", "-") \
        .replace(" ", "-")
    if group not in _SATELLITE_GROUPS:
        return _bad(
            "satellite_group query must be one of "
            f"{sorted(_SATELLITE_GROUPS)}, got {query!r}; "
            "broad groups such as active/starlink are "
            "refused named here because they exceed the "
            "1MB rung cap (use satellite_search)")
    qs = urllib.parse.urlencode(
        {"GROUP": group, "FORMAT": "json"})
    data = fetch(
        f"https://celestrak.org/NORAD/elements/gp.php?{qs}")
    if not isinstance(data, list):
        raise ValueError(
            "elements group rung returned non-array JSON")
    when = datetime.fromtimestamp(now, timezone.utc)
    rows = []
    skipped_invalid = 0
    for raw in data:
        try:
            elements = _validate_elements(raw)
            state = _elements_state(elements, when)
        except Exception:  # noqa: BLE001 - counted, named
            skipped_invalid += 1
            continue
        ecc = float(elements["ECCENTRICITY"])
        semi_major = state["semi_major_km"]
        rows.append({
            "satellite": elements.get("OBJECT_NAME"),
            "object_id": elements.get("OBJECT_ID"),
            "norad_id": elements.get("NORAD_CAT_ID"),
            "elements_epoch_utc": state["epoch"].strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "elements_age_hours": round(
                (when - state["epoch"]).total_seconds()
                / 3600.0, 2),
            "period_minutes": round(
                state["period_minutes"], 2),
            "inclination_deg": _to_float(
                elements["INCLINATION"]),
            "eccentricity": ecc,
            "perigee_altitude_km": round(
                semi_major * (1 - ecc) - EARTH_RADIUS_KM, 2),
            "apogee_altitude_km": round(
                semi_major * (1 + ecc) - EARTH_RADIUS_KM, 2),
            "orbital_regime": _orbital_regime(
                state["period_minutes"], ecc,
                semi_major - EARTH_RADIUS_KM),
            "classification_type": elements.get(
                "CLASSIFICATION_TYPE"),
            "provenance": _prov("satellite_group", now,
                                evidence)})
    rows.sort(key=lambda r: (
        r["elements_age_hours"], str(r["satellite"])))
    matched = len(rows)
    page = rows[:limit]
    regimes: dict[str, int] = {}
    for row in rows:
        regimes[row["orbital_regime"]] = \
            regimes.get(row["orbital_regime"], 0) + 1
    inclinations = [r["inclination_deg"] for r in rows
                    if r["inclination_deg"] is not None]
    return {
        "ok": True, "action": "satellite_group",
        "group": group, "count": len(page),
        "matched": matched, "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_invalid_rows": skipped_invalid,
        "by_orbital_regime": dict(sorted(regimes.items())),
        "inclination_deg_range": (
            [min(inclinations), max(inclinations)]
            if inclinations else None),
        "freshest_elements_age_hours": (
            rows[0]["elements_age_hours"] if rows else None),
        "stalest_elements_age_hours": (
            rows[-1]["elements_age_hours"] if rows else None),
        "satellites": page,
        "note": "CelesTrak GP mean elements for the "
                "closed-allowlist group as published, "
                "freshest elements first; period, "
                "perigee/apogee and regime are derived "
                "locally from mean motion/eccentricity "
                "(labelled derivation, not SGP4); use "
                "satellite with a NORAD id for position "
                "and passes",
        "provenance": _prov("satellite_group", now,
                            evidence)}



_ELECTRON_BANDS = (">=2 MeV",)
_ELECTRON_CHARGING_PFU = 1000.0


def _electron_flux(query: str, hours: int, limit: int,
                   fetch: Callable, now: float,
                   evidence: str) -> dict:
    band = query.strip() or ">=2 MeV"
    if band not in _ELECTRON_BANDS:
        return _bad(
            "electron_flux query must be one of "
            f"{list(_ELECTRON_BANDS)} (the only band the "
            f"GOES primary product publishes), got {query!r}")
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "integral-electrons-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "GOES electron rung returned no series")
    cutoff = now - hours * 3600
    rows = []
    skipped_malformed = 0
    other_band = 0
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        when = _parse_utc(raw.get("time_tag"))
        flux = _to_float(raw.get("flux"))
        if when is None or flux is None:
            if raw.get("energy") == band:
                skipped_malformed += 1
            else:
                other_band += 1
            continue
        if when.timestamp() < cutoff:
            continue
        if raw.get("energy") != band:
            other_band += 1
            continue
        rows.append({
            "time_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "satellite": raw.get("satellite"),
            "energy_band": raw.get("energy"),
            "flux_pfu": flux,
            "provenance": _prov("electron_flux", now,
                                evidence)})
    rows.sort(key=lambda r: r["time_utc"])
    matched = len(rows)
    latest = rows[-1] if rows else None
    peak = max(rows, key=lambda r: r["flux_pfu"],
               default=None)
    page = rows
    if matched > limit:
        stride = matched / float(limit)
        page = [rows[int(i * stride)] for i in range(limit)]
        if page[-1] is not latest:
            page[-1] = latest
    return {
        "ok": True, "action": "electron_flux",
        "energy_band": band, "window_hours": hours,
        "count": len(page), "matched_in_window": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "other_energy_band_rows": other_band,
        "latest": latest, "peak": peak,
        "mean_flux_pfu": (
            sum(r["flux_pfu"] for r in rows) / matched
            if matched else None),
        "samples_at_or_above_charging_threshold": sum(
            1 for r in rows
            if r["flux_pfu"] >= _ELECTRON_CHARGING_PFU),
        "charging_threshold_pfu": _ELECTRON_CHARGING_PFU,
        "samples": page,
        "note": "GOES integral electron flux as published "
                "for the >=2 MeV band (the only band in "
                "the primary product; other bands refuse "
                "named, never substituted); the count of "
                "samples at or above 1000 pfu is derived "
                "here against the published spacecraft-"
                "charging alert threshold and labelled "
                "derived; measured flux only, no "
                "charging forecast is derived",
        "provenance": _prov("electron_flux", now, evidence)}


def _dst_storm_class_derived(dst_nt: float | None) -> str | None:
    """Dst storm class; labelled derived, never SWPC's own.

    Thresholds are the standard Dst storm classification
    (weak -50 < Dst <= -30 nT, moderate -100 < Dst <= -50,
    strong -200 < Dst <= -100, severe Dst <= -200); above
    -30 nT is named ``quiet`` here, not an official scale.
    """
    if dst_nt is None:
        return None
    if dst_nt <= -200.0:
        return "severe"
    if dst_nt <= -100.0:
        return "strong"
    if dst_nt <= -50.0:
        return "moderate"
    if dst_nt <= -30.0:
        return "weak"
    return "quiet"


def _geomagnetic_dst(days: int, limit: int,
                     fetch: Callable, now: float,
                     evidence: str) -> dict:
    data = fetch(
        "https://services.swpc.noaa.gov/products/"
        "kyoto-dst.json")
    if not isinstance(data, list) or not data:
        raise ValueError("Kyoto Dst rung returned no series")
    cutoff = now - days * 86400
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        when = _parse_utc(raw.get("time_tag"))
        dst = _to_float(raw.get("dst"))
        if when is None or dst is None:
            skipped_malformed += 1
            continue
        if when.timestamp() < cutoff:
            continue
        rows.append({
            "time_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "dst_nt": dst,
            "storm_class_derived":
                _dst_storm_class_derived(dst),
            "provenance": _prov("geomagnetic_dst", now,
                                evidence)})
    rows.sort(key=lambda r: r["time_utc"])
    matched = len(rows)
    latest = rows[-1] if rows else None
    minimum = min(rows, key=lambda r: r["dst_nt"],
                  default=None)
    page = rows
    if matched > limit:
        stride = matched / float(limit)
        page = [rows[int(i * stride)] for i in range(limit)]
        if page[-1] is not latest:
            page[-1] = latest
    return {
        "ok": True, "action": "geomagnetic_dst",
        "window_days": days,
        "count": len(page), "matched_in_window": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "latest": latest, "minimum": minimum,
        "mean_dst_nt": (
            sum(r["dst_nt"] for r in rows) / matched
            if matched else None),
        "hours_at_or_below_minus_50nt": sum(
            1 for r in rows if r["dst_nt"] <= -50.0),
        "latest_storm_class_derived":
            _dst_storm_class_derived(
                latest["dst_nt"] if latest else None),
        "minimum_storm_class_derived":
            _dst_storm_class_derived(
                minimum["dst_nt"] if minimum else None),
        "samples": page,
        "note": "Kyoto Dst hourly index in nT as published "
                "by SWPC (quicklook values can be revised "
                "by Kyoto; the product carries no "
                "revision flag, named here); storm class "
                "is derived here from the standard Dst "
                "thresholds (weak <=-30, moderate <=-50, "
                "strong <=-100, severe <=-200 nT) and "
                "labelled derived, quiet above -30 nT "
                "is not an official scale value",
        "provenance": _prov("geomagnetic_dst", now,
                            evidence)}


def _fireballs(days: int, limit: int, sort: str,
               fetch: Callable, now: float,
               evidence: str) -> dict:
    # The API page is bounded at 100 newest events; the
    # day window filters locally and the bound is named
    # in the result, never silently widened.
    data = fetch(
        "https://ssd-api.jpl.nasa.gov/fireball.api"
        "?limit=100&sort=-date")
    if not isinstance(data, dict):
        raise ValueError(
            "fireball rung returned non-object JSON")
    fields = data.get("fields")
    records = data.get("data")
    if not isinstance(fields, list) \
            or not isinstance(records, list):
        raise ValueError(
            "fireball rung missing fields/data arrays")
    cutoff = now - days * 86400
    rows = []
    skipped_malformed = 0
    outside_window = 0
    for raw in records:
        if not isinstance(raw, list) \
                or len(raw) != len(fields):
            skipped_malformed += 1
            continue
        item = dict(zip(fields, raw))
        when = _parse_utc(item.get("date"))
        if when is None:
            skipped_malformed += 1
            continue
        if when.timestamp() < cutoff:
            outside_window += 1
            continue
        lat = _to_float(item.get("lat"))
        if lat is not None and item.get("lat-dir") == "S":
            lat = -lat
        lon = _to_float(item.get("lon"))
        if lon is not None and item.get("lon-dir") == "W":
            lon = -lon
        rows.append({
            "date_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "radiated_energy_10e10_j":
                _to_float(item.get("energy")),
            "impact_energy_kt":
                _to_float(item.get("impact-e")),
            "latitude": lat, "longitude": lon,
            "altitude_km": _to_float(item.get("alt")),
            "velocity_km_s": _to_float(item.get("vel")),
            "provenance": _prov("fireballs", now,
                                evidence)})
    if sort == "energy":
        rows.sort(
            key=lambda r: (
                r["impact_energy_kt"] is not None,
                r["impact_energy_kt"] or 0.0),
            reverse=True)
    else:
        rows.sort(key=lambda r: r["date_utc"],
                  reverse=True)
    matched = len(rows)
    page = rows[:limit]
    energies = [r["impact_energy_kt"] for r in rows
                if r["impact_energy_kt"] is not None]
    return {
        "ok": True, "action": "fireballs",
        "window_days": days, "sort": sort,
        "count": len(page), "matched_in_window": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "outside_window_rows": outside_window,
        "api_page_bound": 100,
        "api_total_reported": data.get("count"),
        "max_impact_energy_kt": (
            max(energies) if energies else None),
        "total_impact_energy_kt": (
            sum(energies) if energies else None),
        "with_velocity": sum(
            1 for r in rows
            if r["velocity_km_s"] is not None),
        "fireballs": page,
        "note": "JPL fireball/bolide events as published; "
                "the API page is bounded at the 100 "
                "newest events and the day window filters "
                "that page locally, so a wide window "
                "cannot see past the bound (named, not "
                "widened); null velocity/altitude stay "
                "null, never invented; impact energy is "
                "JPL's published estimate, not derived "
                "here",
        "provenance": _prov("fireballs", now, evidence)}


_RADIO_SCHEDULES = ("all", "morning", "noon", "afternoon")
_SCALE_VIEWS = ("all", "current", "yesterday", "forecast")


def _goes_magnetometer(hours: int, limit: int,
                       fetch: Callable, now: float,
                       evidence: str) -> dict:
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "magnetometers-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "GOES magnetometer rung returned no series")
    cutoff = now - hours * 3600
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        when = _parse_utc(raw.get("time_tag"))
        total = _to_float(raw.get("total"))
        if when is None or total is None:
            skipped_malformed += 1
            continue
        if when.timestamp() < cutoff:
            continue
        rows.append({
            "time_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "satellite": raw.get("satellite"),
            "he_nt": _to_float(raw.get("He")),
            "hp_nt": _to_float(raw.get("Hp")),
            "hn_nt": _to_float(raw.get("Hn")),
            "total_nt": total,
            "arcjet_flag": raw.get("arcjet_flag")
                if isinstance(raw.get("arcjet_flag"), bool)
                else None,
            "provenance": _prov("goes_magnetometer", now,
                                evidence)})
    rows.sort(key=lambda r: r["time_utc"])
    matched = len(rows)
    latest = rows[-1] if rows else None
    page = rows
    if matched > limit:
        stride = matched / float(limit)
        page = [rows[int(i * stride)] for i in range(limit)]
        if page[-1] is not latest:
            page[-1] = latest
    totals = [r["total_nt"] for r in rows]
    return {
        "ok": True, "action": "goes_magnetometer",
        "window_hours": hours,
        "count": len(page), "matched_in_window": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "latest": latest,
        "min_total_nt": min(totals) if totals else None,
        "max_total_nt": max(totals) if totals else None,
        "mean_total_nt_derived": (
            sum(totals) / matched if matched else None),
        "total_range_nt_derived": (
            max(totals) - min(totals) if totals else None),
        "arcjet_flagged_samples": sum(
            1 for r in rows if r["arcjet_flag"] is True),
        "samples": page,
        "note": "GOES primary magnetometer He/Hp/Hn/total "
                "field in nT as published; a non-bool "
                "arcjet flag stays null, never coerced; "
                "mean and range of total field are "
                "derived here and labelled derived; "
                "geostationary field only, no storm "
                "verdict is derived from it",
        "provenance": _prov("goes_magnetometer", now,
                            evidence)}


def _solar_radio_flux(query: str, days: int, limit: int,
                      fetch: Callable, now: float,
                      evidence: str) -> dict:
    schedule = query.strip().lower() or "all"
    if schedule not in _RADIO_SCHEDULES:
        return _bad(
            "solar_radio_flux query must be one of "
            f"{list(_RADIO_SCHEDULES)} (reporting "
            f"schedule), got {query!r}")
    data = fetch(
        "https://services.swpc.noaa.gov/json/"
        "f107_cm_flux.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "F10.7 radio flux rung returned no series")
    cutoff = now - days * 86400
    rows = []
    skipped_malformed = 0
    other_schedule = 0
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        when = _parse_utc(raw.get("time_tag"))
        flux = _to_float(raw.get("flux"))
        if when is None or flux is None or \
                _to_float(raw.get("frequency")) != 2800.0:
            skipped_malformed += 1
            continue
        if when.timestamp() < cutoff:
            continue
        published = str(
            raw.get("reporting_schedule") or "").lower()
        if schedule != "all" and published != schedule:
            other_schedule += 1
            continue
        rows.append({
            "time_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "frequency_mhz": 2800,
            "flux_sfu": flux,
            "reporting_schedule":
                raw.get("reporting_schedule"),
            "ninety_day_mean_sfu":
                _to_float(raw.get("ninety_day_mean")),
            "provenance": _prov("solar_radio_flux", now,
                                evidence)})
    rows.sort(key=lambda r: r["time_utc"])
    matched = len(rows)
    latest = rows[-1] if rows else None
    page = rows
    if matched > limit:
        stride = matched / float(limit)
        page = [rows[int(i * stride)] for i in range(limit)]
        if page[-1] is not latest:
            page[-1] = latest
    fluxes = [r["flux_sfu"] for r in rows]
    return {
        "ok": True, "action": "solar_radio_flux",
        "schedule": schedule, "window_days": days,
        "count": len(page), "matched_in_window": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "other_schedule_rows": other_schedule,
        "latest": latest,
        "max_flux_sfu": max(fluxes) if fluxes else None,
        "mean_flux_sfu_derived": (
            sum(fluxes) / matched if matched else None),
        "samples": page,
        "note": "F10.7 cm (2800 MHz) solar radio flux in "
                "solar flux units as published by SWPC; "
                "the 90-day mean is SWPC's published "
                "value and stays null where the product "
                "publishes null, never recomputed; the "
                "window mean is derived here and "
                "labelled derived",
        "provenance": _prov("solar_radio_flux", now,
                            evidence)}


def _noaa_scales(query: str, limit: int, fetch: Callable,
                 now: float, evidence: str) -> dict:
    view = query.strip().lower() or "all"
    if view not in _SCALE_VIEWS:
        return _bad(
            "noaa_scales query must be one of "
            f"{list(_SCALE_VIEWS)}, got {query!r}")
    data = fetch(
        "https://services.swpc.noaa.gov/products/"
        "noaa-scales.json")
    if not isinstance(data, dict) or not data:
        raise ValueError(
            "NOAA scales rung returned no product")
    wanted = {"all": None, "current": {0},
              "yesterday": {-1},
              "forecast": {1, 2, 3}}[view]
    rows = []
    skipped_malformed = 0
    for key, raw in data.items():
        try:
            offset = int(key)
        except (TypeError, ValueError):
            skipped_malformed += 1
            continue
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        if wanted is not None and offset not in wanted:
            continue
        families = {}
        for family in ("R", "S", "G"):
            block = raw.get(family)
            if not isinstance(block, dict):
                block = {}
            families[family.lower()] = {
                "scale": block.get("Scale"),
                "text": block.get("Text"),
                "minor_probability_percent":
                    _to_float(block.get("MinorProb")),
                "major_probability_percent":
                    _to_float(block.get("MajorProb")),
                "probability_percent":
                    _to_float(block.get("Prob"))}
        rows.append({
            "day_offset": offset,
            "date": raw.get("DateStamp"),
            "time_utc": raw.get("TimeStamp"),
            **families,
            "provenance": _prov("noaa_scales", now,
                                evidence)})
    rows.sort(key=lambda r: r["day_offset"])
    matched = len(rows)
    page = rows[:limit]

    def max_scale(family, offsets):
        values = []
        for row in rows:
            if offsets is not None and \
                    row["day_offset"] not in offsets:
                continue
            value = _to_float(row[family]["scale"])
            if value is not None:
                values.append(value)
        return max(values) if values else None

    return {
        "ok": True, "action": "noaa_scales", "view": view,
        "count": len(page), "matched": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "current": next(
            (r for r in rows if r["day_offset"] == 0),
            None),
        "max_forecast_g_scale_derived":
            max_scale("g", {1, 2, 3}),
        "max_g_scale_derived": max_scale("g", None),
        "max_r_scale_derived": max_scale("r", None),
        "max_s_scale_derived": max_scale("s", None),
        "days": page,
        "note": "NOAA R/S/G scales and probabilities as "
                "published by SWPC (day_offset -1 "
                "yesterday, 0 current, 1-3 forecast); "
                "null scale/text/probability stay null, "
                "never filled from another day; maxima "
                "across published scales are derived "
                "here and labelled derived",
        "provenance": _prov("noaa_scales", now, evidence)}


_PROTON_CHANNELS = ("all", "P1", "P2A", "P2B", "P3", "P4",
                    "P5", "P6", "P7", "P8A", "P8B", "P8C",
                    "P9", "P10")
_ELECTRON_ENERGIES = ("all", "79", "134", "186", "271",
                      "378", "548", "865", "1509", "2205",
                      "2894")


def _differential_series(action, query, hours, limit, fetch,
                         now, evidence):
    if action == "differential_proton_flux":
        channel = query.strip().upper() or "ALL"
        if channel == "ALL":
            channel = "all"
        if channel not in _PROTON_CHANNELS:
            return _bad(
                "differential_proton_flux query must be "
                f"one of {list(_PROTON_CHANNELS)} "
                f"(channel), got {query!r}")
        wanted = None if channel == "all" else channel
        url = ("https://services.swpc.noaa.gov/json/goes/"
               "primary/differential-protons-1-day.json")
        label = channel
    else:
        energy = query.strip().lower().removesuffix(
            "kev").strip() or "all"
        if energy not in _ELECTRON_ENERGIES:
            return _bad(
                "differential_electron_flux query must "
                f"be one of {list(_ELECTRON_ENERGIES)} "
                f"(energy keV), got {query!r}")
        wanted = None if energy == "all" else energy + " keV"
        url = ("https://services.swpc.noaa.gov/json/goes/"
               "primary/differential-electrons-1-day.json")
        label = energy
    data = fetch(url)
    if not isinstance(data, list) or not data:
        raise ValueError(
            f"{action} rung returned no series")
    cutoff = now - hours * 3600
    rows = []
    skipped_malformed = 0
    other_channel = 0
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        when = _parse_utc(raw.get("time_tag"))
        flux = _to_float(raw.get("flux"))
        if when is None or flux is None:
            skipped_malformed += 1
            continue
        if when.timestamp() < cutoff:
            continue
        key = raw.get("channel") if action == \
            "differential_proton_flux" else raw.get("energy")
        if wanted is not None and key != wanted:
            other_channel += 1
            continue
        yaw = raw.get("yaw_flip")
        rows.append({
            "time_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "satellite": raw.get("satellite"),
            "channel": raw.get("channel"),
            "energy": raw.get("energy"),
            "flux": flux,
            "yaw_flip": yaw if isinstance(yaw, int)
                and not isinstance(yaw, bool) else None,
            "provenance": _prov(action, now, evidence)})
    rows.sort(key=lambda r: (r["time_utc"],
                             str(r["channel"]),
                             str(r["energy"])))
    matched = len(rows)
    latest = rows[-1] if rows else None
    page = rows
    if matched > limit:
        stride = matched / float(limit)
        page = [rows[int(i * stride)] for i in range(limit)]
        if page[-1] is not latest:
            page[-1] = latest
    fluxes = [r["flux"] for r in rows]
    return {
        "ok": True, "action": action, "query": label,
        "window_hours": hours,
        "count": len(page), "matched_in_window": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "other_channel_rows": other_channel,
        "channels_present": sorted({
            str(r["channel"] or r["energy"]) for r in rows}),
        "latest": latest,
        "max_flux": max(fluxes) if fluxes else None,
        "mean_flux_derived": (
            sum(fluxes) / matched if matched else None),
        "samples": page,
        "note": "GOES primary differential particle flux "
                "by energy channel as published by SWPC; "
                "a non-int yaw-flip flag stays null, "
                "never coerced; max is the published "
                "maximum in window and the mean is "
                "derived here and labelled derived; "
                "differential flux is not integral flux "
                "and no S-scale or charging verdict is "
                "derived from it",
        "provenance": _prov(action, now, evidence)}


def _planetary_k_minute(hours, limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/"
        "planetary_k_index_1m.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "planetary K 1-minute rung returned no series")
    cutoff = now - hours * 3600
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        when = _parse_utc(raw.get("time_tag"))
        estimated = _to_float(raw.get("estimated_kp"))
        if when is None or estimated is None:
            skipped_malformed += 1
            continue
        if when.timestamp() < cutoff:
            continue
        index = raw.get("kp_index")
        rows.append({
            "time_utc": when.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "kp_index": index if isinstance(index, int)
                and not isinstance(index, bool) else None,
            "estimated_kp": estimated,
            "kp_label": raw.get("kp"),
            "provenance": _prov("planetary_k_minute", now,
                                evidence)})
    rows.sort(key=lambda r: r["time_utc"])
    matched = len(rows)
    latest = rows[-1] if rows else None
    page = rows
    if matched > limit:
        stride = matched / float(limit)
        page = [rows[int(i * stride)] for i in range(limit)]
        if page[-1] is not latest:
            page[-1] = latest
    values = [r["estimated_kp"] for r in rows]
    return {
        "ok": True, "action": "planetary_k_minute",
        "window_hours": hours,
        "count": len(page), "matched_in_window": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "zero_results_named": matched == 0,
        "skipped_malformed_rows": skipped_malformed,
        "latest": latest,
        "max_estimated_kp": max(values) if values else None,
        "mean_estimated_kp_derived": (
            sum(values) / matched if matched else None),
        "kp_ge_5_samples_derived": sum(
            1 for v in values if v >= 5.0),
        "samples": page,
        "note": "SWPC planetary K index 1-minute "
                "estimated kp and label as published; "
                "the product carries only recent "
                "minutes, so a longer window matches "
                "only what the product holds, named by "
                "matched_in_window; mean and Kp>=5 "
                "sample count are derived here and "
                "labelled derived",
        "provenance": _prov("planetary_k_minute", now,
                            evidence)}


def _xray_flare_latest(fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "xray-flares-latest.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "xray flare latest rung returned no flare")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        begin = _parse_utc(raw.get("begin_time"))
        end = _parse_utc(raw.get("end_time"))
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw.get("time_tag")
                if isinstance(raw.get("time_tag"), str)
                else None,
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "current_class": raw.get("current_class")
                if isinstance(raw.get("current_class"), str)
                else None,
            "current_ratio": _to_float(
                raw.get("current_ratio")),
            "begin_time": raw.get("begin_time")
                if isinstance(raw.get("begin_time"), str)
                else None,
            "begin_class": raw.get("begin_class")
                if isinstance(raw.get("begin_class"), str)
                else None,
            "max_time": raw.get("max_time")
                if isinstance(raw.get("max_time"), str)
                else None,
            "max_class": raw.get("max_class")
                if isinstance(raw.get("max_class"), str)
                else None,
            "max_xrlong": _to_float(raw.get("max_xrlong")),
            "end_time": raw.get("end_time")
                if isinstance(raw.get("end_time"), str)
                else None,
            "end_class": raw.get("end_class")
                if isinstance(raw.get("end_class"), str)
                else None,
            "duration_minutes_derived": (
                (end - begin).total_seconds() / 60.0
                if begin is not None and end is not None
                and end >= begin else None),
            "provenance": _prov("xray_flare_latest", now,
                                evidence)})
    if not rows:
        raise ValueError(
            "xray flare latest rung returned no flare")
    return {
        "ok": True, "action": "xray_flare_latest",
        "count": len(rows),
        "skipped_malformed_rows": skipped_malformed,
        "latest": rows[-1], "flares": rows,
        "note": "GOES primary latest X-ray flare event "
                "classes and times as published by SWPC; "
                "a non-int satellite stays null, never "
                "coerced; duration is derived here and "
                "labelled derived; one latest event is "
                "not a flare catalog or forecast",
        "provenance": _prov("xray_flare_latest", now,
                            evidence)}


def _solar_cycle_observed(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/solar-cycle/"
        "observed-solar-cycle-indices.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "solar cycle observed rung returned no series")
    rows = []
    skipped_malformed = 0
    sentinel_nulls = 0

    def clean(value):
        nonlocal sentinel_nulls
        number = _to_float(value)
        if number is not None and number == -1.0:
            sentinel_nulls += 1
            return None
        return number

    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time-tag"), str):
            skipped_malformed += 1
            continue
        rows.append({
            "month": raw["time-tag"],
            "ssn": clean(raw.get("ssn")),
            "smoothed_ssn": clean(
                raw.get("smoothed_ssn")),
            "observed_swpc_ssn": clean(
                raw.get("observed_swpc_ssn")),
            "smoothed_swpc_ssn": clean(
                raw.get("smoothed_swpc_ssn")),
            "f10_7": clean(raw.get("f10.7")),
            "smoothed_f10_7": clean(
                raw.get("smoothed_f10.7")),
            "provenance": _prov(
                "solar_cycle_observed", now, evidence)})
    rows.sort(key=lambda r: r["month"])
    matched = len(rows)
    page = rows[-limit:] if matched > limit else rows
    ssns = [r["ssn"] for r in rows if r["ssn"] is not None]
    return {
        "ok": True, "action": "solar_cycle_observed",
        "count": len(page), "matched_months": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "sentinel_nulls": sentinel_nulls,
        "latest": page[-1] if page else None,
        "max_ssn_derived": max(ssns) if ssns else None,
        "months": page,
        "note": "SWPC observed monthly sunspot number and "
                "F10.7 as published; the product -1 "
                "sentinel stays null and is counted, "
                "never read as a measurement; the "
                "all-product maximum is derived here "
                "and labelled derived",
        "provenance": _prov("solar_cycle_observed", now,
                            evidence)}


def _solar_cycle_predicted(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/solar-cycle/"
        "predicted-solar-cycle.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "solar cycle predicted rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time-tag"), str):
            skipped_malformed += 1
            continue
        high = _to_float(raw.get("high_ssn"))
        low = _to_float(raw.get("low_ssn"))
        rows.append({
            "month": raw["time-tag"],
            "predicted_ssn": _to_float(
                raw.get("predicted_ssn")),
            "high_ssn": high, "low_ssn": low,
            "high25_ssn": _to_float(raw.get("high25_ssn")),
            "low25_ssn": _to_float(raw.get("low25_ssn")),
            "predicted_f10_7": _to_float(
                raw.get("predicted_f10.7")),
            "high_f10_7": _to_float(raw.get("high_f10.7")),
            "low_f10_7": _to_float(raw.get("low_f10.7")),
            "ssn_spread_derived": (
                high - low if high is not None
                and low is not None else None),
            "provenance": _prov(
                "solar_cycle_predicted", now, evidence)})
    rows.sort(key=lambda r: r["month"])
    matched = len(rows)
    page = rows[:limit]
    predicted = [r["predicted_ssn"] for r in rows
                 if r["predicted_ssn"] is not None]
    return {
        "ok": True, "action": "solar_cycle_predicted",
        "count": len(page), "matched_months": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "first": page[0] if page else None,
        "max_predicted_ssn_derived": (
            max(predicted) if predicted else None),
        "months": page,
        "note": "SWPC predicted monthly sunspot number "
                "and F10.7 with high/low bands as "
                "published; a prediction is not an "
                "observation; spread and maximum are "
                "derived here and labelled derived",
        "provenance": _prov("solar_cycle_predicted", now,
                            evidence)}


def _aurora_ovation(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/"
        "ovation_aurora_latest.json")
    if not isinstance(data, dict) or not isinstance(
            data.get("coordinates"), list) \
            or not data["coordinates"]:
        raise ValueError(
            "aurora ovation rung returned no grid")
    cells = []
    skipped_malformed = 0
    for raw in data["coordinates"]:
        if not isinstance(raw, (list, tuple)) \
                or len(raw) != 3:
            skipped_malformed += 1
            continue
        lon = _to_float(raw[0])
        lat = _to_float(raw[1])
        prob = _to_float(raw[2])
        if lon is None or lat is None or prob is None \
                or not -90.0 <= lat <= 90.0:
            skipped_malformed += 1
            continue
        cells.append({
            "longitude": lon, "latitude": lat,
            "aurora_probability": prob,
            "provenance": _prov("aurora_ovation", now,
                                evidence)})
    if not cells:
        raise ValueError(
            "aurora ovation rung returned no grid")
    ranked = sorted(
        cells,
        key=lambda c: (-c["aurora_probability"],
                       c["longitude"], c["latitude"]))
    page = ranked[:limit]
    return {
        "ok": True, "action": "aurora_ovation",
        "observation_time": data.get("Observation Time")
            if isinstance(data.get("Observation Time"), str)
            else None,
        "forecast_time": data.get("Forecast Time")
            if isinstance(data.get("Forecast Time"), str)
            else None,
        "data_format": data.get("Data Format")
            if isinstance(data.get("Data Format"), str)
            else None,
        "count": len(page), "grid_cells": len(cells),
        "page_cap": limit,
        "more_named": len(cells) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "max_probability_derived":
            ranked[0]["aurora_probability"],
        "cells_ge_10_derived": sum(
            1 for c in cells
            if c["aurora_probability"] >= 10),
        "cells_ge_50_derived": sum(
            1 for c in cells
            if c["aurora_probability"] >= 50),
        "top_cells": page,
        "note": "SWPC OVATION aurora probability grid as "
                "published; top cells, maximum and "
                "threshold counts are derived here and "
                "labelled derived; a grid probability "
                "is not a local visibility guarantee",
        "provenance": _prov("aurora_ovation", now,
                            evidence)}


def _xray_flares_7day(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "xray-flares-7-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "xray flares 7day rung returned no flares")
    rows = []
    skipped_malformed = 0
    by_class_letter = {}
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        begin = _parse_utc(raw.get("begin_time"))
        end = _parse_utc(raw.get("end_time"))
        satellite = raw.get("satellite")
        max_class = raw.get("max_class") \
            if isinstance(raw.get("max_class"), str) \
            else None
        if max_class:
            letter = max_class[0].upper()
            by_class_letter[letter] = \
                by_class_letter.get(letter, 0) + 1
        rows.append({
            "time_tag": raw.get("time_tag")
                if isinstance(raw.get("time_tag"), str)
                else None,
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "begin_time": raw.get("begin_time")
                if isinstance(raw.get("begin_time"), str)
                else None,
            "begin_class": raw.get("begin_class")
                if isinstance(raw.get("begin_class"), str)
                else None,
            "max_time": raw.get("max_time")
                if isinstance(raw.get("max_time"), str)
                else None,
            "max_class": max_class,
            "max_xrlong": _to_float(raw.get("max_xrlong")),
            "max_ratio": _to_float(raw.get("max_ratio")),
            "end_time": raw.get("end_time")
                if isinstance(raw.get("end_time"), str)
                else None,
            "end_class": raw.get("end_class")
                if isinstance(raw.get("end_class"), str)
                else None,
            "duration_minutes_derived": (
                (end - begin).total_seconds() / 60.0
                if begin is not None and end is not None
                and end >= begin else None),
            "provenance": _prov("xray_flares_7day", now,
                                evidence)})
    if not rows:
        raise ValueError(
            "xray flares 7day rung returned no flares")
    rows.sort(key=lambda r: r["begin_time"] or "")
    matched = len(rows)
    page = rows[-limit:] if matched > limit else rows
    fluxes = [r["max_xrlong"] for r in rows
              if r["max_xrlong"] is not None]
    return {
        "ok": True, "action": "xray_flares_7day",
        "count": len(page), "matched_flares": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "by_max_class_letter_derived": dict(
            sorted(by_class_letter.items())),
        "max_xrlong_derived": max(fluxes) if fluxes else None,
        "flares": page,
        "note": "GOES primary 7-day X-ray flare events "
                "classes and times as published by SWPC; "
                "a non-int satellite and null max_ratio "
                "stay null, never coerced; duration, "
                "class-letter counts and maximum flux "
                "are derived here and labelled derived",
        "provenance": _prov("xray_flares_7day", now,
                            evidence)}


def _solar_probabilities(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/"
        "solar_probabilities.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "solar probabilities rung returned no days")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("date"), str):
            skipped_malformed += 1
            continue
        rows.append({
            "date": raw["date"],
            "c_class_1_day": _to_float(
                raw.get("c_class_1_day")),
            "c_class_2_day": _to_float(
                raw.get("c_class_2_day")),
            "c_class_3_day": _to_float(
                raw.get("c_class_3_day")),
            "m_class_1_day": _to_float(
                raw.get("m_class_1_day")),
            "m_class_2_day": _to_float(
                raw.get("m_class_2_day")),
            "m_class_3_day": _to_float(
                raw.get("m_class_3_day")),
            "x_class_1_day": _to_float(
                raw.get("x_class_1_day")),
            "x_class_2_day": _to_float(
                raw.get("x_class_2_day")),
            "x_class_3_day": _to_float(
                raw.get("x_class_3_day")),
            "protons_10mev_1_day": _to_float(
                raw.get("10mev_protons_1_day")),
            "protons_10mev_2_day": _to_float(
                raw.get("10mev_protons_2_day")),
            "protons_10mev_3_day": _to_float(
                raw.get("10mev_protons_3_day")),
            "polar_cap_absorption": raw.get(
                "polar_cap_absorption")
                if isinstance(
                    raw.get("polar_cap_absorption"), str)
                else None,
            "provenance": _prov(
                "solar_probabilities", now, evidence)})
    if not rows:
        raise ValueError(
            "solar probabilities rung returned no days")
    rows.sort(key=lambda r: r["date"], reverse=True)
    matched = len(rows)
    page = rows[:limit]
    c1 = [r["c_class_1_day"] for r in rows
          if r["c_class_1_day"] is not None]
    return {
        "ok": True, "action": "solar_probabilities",
        "count": len(page), "matched_days": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[0] if page else None,
        "max_c_class_1_day_derived":
            max(c1) if c1 else None,
        "days": page,
        "note": "SWPC daily C/M/X flare and >=10 MeV "
                "proton probabilities and polar cap "
                "absorption as published; a probability "
                "is not an event or observation; the "
                "maximum is derived here and labelled "
                "derived",
        "provenance": _prov("solar_probabilities", now,
                            evidence)}

def _xray_flare_latest_secondary(limit, fetch, now,
                                 evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/xray-flares-latest.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "secondary xray flare latest rung returned "
            "no flare")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        begin = _parse_utc(raw.get("begin_time"))
        end = _parse_utc(raw.get("end_time"))
        satellite = raw.get("satellite")
        row = {"provenance": _prov(
            "xray_flare_latest_secondary", now, evidence)}
        row["satellite"] = satellite \
            if isinstance(satellite, int) \
            and not isinstance(satellite, bool) else None
        for key in ("time_tag", "current_class",
                    "begin_time", "begin_class", "max_time",
                    "max_class", "end_time", "end_class",
                    "max_ratio_time"):
            row[key] = raw.get(key) \
                if isinstance(raw.get(key), str) else None
        for key in ("current_ratio", "current_int_xrlong",
                    "max_xrlong", "max_ratio"):
            row[key] = _to_float(raw.get(key))
        row["duration_minutes_derived"] = (
            (end - begin).total_seconds() / 60.0
            if begin is not None and end is not None
            and end >= begin else None)
        rows.append(row)
    if not rows:
        raise ValueError(
            "secondary xray flare latest rung returned "
            "no flare")
    page = rows[-limit:]
    return {
        "ok": True,
        "action": "xray_flare_latest_secondary",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "flares": page,
        "note": "GOES secondary latest X-ray flare event "
                "classes and times as published by SWPC; "
                "a non-int satellite and null "
                "current_ratio stay null, never coerced; "
                "duration is derived here and labelled "
                "derived; the secondary satellite is a "
                "cross-check, not the primary catalog "
                "or a forecast",
        "provenance": _prov(
            "xray_flare_latest_secondary", now, evidence)}


def _electron_flux_3day(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "integral-electrons-3-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "electron flux 3day rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "electron_flux_3day", now, evidence)})
    if not rows:
        raise ValueError(
            "electron flux 3day rung returned no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "electron_flux_3day",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows_ge_1000_pfu_derived": sum(
            1 for f in fluxes if f >= 1000),
        "rows": page,
        "note": "GOES primary integral electron flux "
                "(>=2 MeV) 3-day series as published by "
                "SWPC; a null flux stays null; maximum "
                "and >=1000 pfu count are derived here "
                "and labelled derived; charging risk "
                "is not assessed here",
        "provenance": _prov(
            "electron_flux_3day", now, evidence)}


def _solar_flux_10cm(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/products/summary/"
        "10cm-flux.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "solar flux 10cm rung returned no summary")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        rows.append({
            "time_tag": raw["time_tag"],
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "solar_flux_10cm", now, evidence)})
    if not rows:
        raise ValueError(
            "solar flux 10cm rung returned no summary")
    rows.sort(key=lambda r: r["time_tag"], reverse=True)
    page = rows[:limit]
    return {
        "ok": True, "action": "solar_flux_10cm",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[0] if page else None,
        "rows": page,
        "note": "SWPC 10cm flux summary value and "
                "time_tag as published; a null flux "
                "stays null, and this summary is not "
                "the F10.7 daily series or a forecast",
        "provenance": _prov(
            "solar_flux_10cm", now, evidence)}

def _proton_flux_3day(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "integral-protons-3-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "proton flux 3day rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "proton_flux_3day", now, evidence)})
    if not rows:
        raise ValueError(
            "proton flux 3day rung returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "proton_flux_3day",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "s1_threshold_rows_derived": sum(
            1 for r in rows
            if r["energy"] == ">=10 MeV"
            and r["flux"] is not None and r["flux"] >= 10),
        "rows": page,
        "note": "GOES primary integral proton flux by "
                "energy channel, 3-day series as "
                "published by SWPC; a null flux and a "
                "non-int satellite stay null; maximum, "
                "energy list and the >=10 MeV >=10 pfu "
                "S1-threshold row count are derived "
                "here and labelled derived; an S-scale "
                "event is not declared here",
        "provenance": _prov(
            "proton_flux_3day", now, evidence)}


def _boulder_k_minute(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/"
        "boulder_k_index_1m.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "boulder k minute rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        rows.append({
            "time_tag": raw["time_tag"],
            "k_index": _to_float(raw.get("k_index")),
            "provenance": _prov(
                "boulder_k_minute", now, evidence)})
    if not rows:
        raise ValueError(
            "boulder k minute rung returned no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    values = [r["k_index"] for r in rows
              if r["k_index"] is not None]
    return {
        "ok": True, "action": "boulder_k_minute",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_k_index_derived":
            max(values) if values else None,
        "mean_k_index_derived": (
            sum(values) / len(values) if values else None),
        "rows_ge_5_derived": sum(
            1 for v in values if v >= 5),
        "rows": page,
        "note": "Boulder local K index 1-minute series "
                "as published by SWPC; a null k_index "
                "stays null; maximum, mean and k>=5 "
                "count are derived here and labelled "
                "derived; this is a local Boulder index, "
                "not planetary Kp and not a storm "
                "declaration",
        "provenance": _prov(
            "boulder_k_minute", now, evidence)}


def _electron_flux_secondary(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/integral-electrons-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "electron flux secondary rung returned "
            "no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "electron_flux_secondary", now, evidence)})
    if not rows:
        raise ValueError(
            "electron flux secondary rung returned "
            "no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "electron_flux_secondary",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows_ge_1000_pfu_derived": sum(
            1 for f in fluxes if f >= 1000),
        "rows": page,
        "note": "GOES secondary integral electron flux "
                "(>=2 MeV) 1-day series as published by "
                "SWPC; a null flux and a non-int "
                "satellite stay null; maximum and "
                ">=1000 pfu count are derived here and "
                "labelled derived; the secondary "
                "satellite is a cross-check, not the "
                "primary series, and charging risk is "
                "not assessed here",
        "provenance": _prov(
            "electron_flux_secondary", now, evidence)}

def _proton_flux_secondary(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/integral-protons-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "proton flux secondary rung returned "
            "no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "proton_flux_secondary", now, evidence)})
    if not rows:
        raise ValueError(
            "proton flux secondary rung returned "
            "no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "proton_flux_secondary",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "s1_threshold_rows_derived": sum(
            1 for r in rows
            if r["energy"] == ">=10 MeV"
            and r["flux"] is not None and r["flux"] >= 10),
        "rows": page,
        "note": "GOES secondary integral proton flux "
                "by energy channel, 1-day series as "
                "published by SWPC; a null flux and a "
                "non-int satellite stay null; maximum, "
                "energy list and the >=10 MeV >=10 pfu "
                "S1-threshold row count are derived "
                "here and labelled derived; the "
                "secondary satellite is a cross-check, "
                "not the primary series, and an "
                "S-scale event is not declared here",
        "provenance": _prov(
            "proton_flux_secondary", now, evidence)}


def _magnetometer_secondary(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/magnetometers-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "magnetometer secondary rung returned "
            "no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        arcjet = raw.get("arcjet_flag")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "he": _to_float(raw.get("He")),
            "hp": _to_float(raw.get("Hp")),
            "hn": _to_float(raw.get("Hn")),
            "total": _to_float(raw.get("total")),
            "arcjet_flag": arcjet
                if isinstance(arcjet, bool) else None,
            "provenance": _prov(
                "magnetometer_secondary", now,
                evidence)})
    if not rows:
        raise ValueError(
            "magnetometer secondary rung returned "
            "no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    totals = [r["total"] for r in rows
              if r["total"] is not None]
    return {
        "ok": True, "action": "magnetometer_secondary",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_total_derived":
            max(totals) if totals else None,
        "mean_total_derived": (
            sum(totals) / len(totals)
            if totals else None),
        "arcjet_rows_derived": sum(
            1 for r in rows if r["arcjet_flag"] is True),
        "rows": page,
        "note": "GOES secondary magnetometer field "
                "(He/Hp/Hn/total) 1-day series as "
                "published by SWPC; null field values, "
                "a non-int satellite and a non-bool "
                "arcjet_flag stay null; maximum/mean "
                "total and arcjet-flag row count are "
                "derived here and labelled derived; "
                "the secondary satellite is a "
                "cross-check, not the primary series",
        "provenance": _prov(
            "magnetometer_secondary", now, evidence)}


def _xray_flux_secondary(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/xrays-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "xray flux secondary rung returned "
            "no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "observed_flux": _to_float(
                raw.get("observed_flux")),
            "electron_correction": _to_float(
                raw.get("electron_correction")),
            "provenance": _prov(
                "xray_flux_secondary", now, evidence)})
    if not rows:
        raise ValueError(
            "xray flux secondary rung returned "
            "no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "xray_flux_secondary",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES secondary X-ray flux by energy "
                "band, 1-day series as published by "
                "SWPC; null flux/observed_flux/"
                "electron_correction and a non-int "
                "satellite stay null; maximum flux and "
                "energy list are derived here and "
                "labelled derived; the secondary "
                "satellite is a cross-check, not the "
                "primary flare-activity series, and a "
                "flare class is not declared here",
        "provenance": _prov(
            "xray_flux_secondary", now, evidence)}

def _differential_electron_flux_3day(
        limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "primary/differential-electrons-3-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "differential electron flux 3day rung "
            "returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "differential_electron_flux_3day",
                now, evidence)})
    if not rows:
        raise ValueError(
            "differential electron flux 3day rung "
            "returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True,
        "action": "differential_electron_flux_3day",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES primary differential electron "
                "flux by energy, 3-day series as "
                "published by SWPC; null flux, a "
                "non-int satellite and a non-str "
                "energy stay null; maximum flux and "
                "energy list are derived here and "
                "labelled derived; differential flux "
                "is not integral flux",
        "provenance": _prov(
            "differential_electron_flux_3day",
            now, evidence)}


def _magnetometer_3day(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "primary/magnetometers-3-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "magnetometer 3day rung returned "
            "no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        arcjet = raw.get("arcjet_flag")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "he": _to_float(raw.get("He")),
            "hp": _to_float(raw.get("Hp")),
            "hn": _to_float(raw.get("Hn")),
            "total": _to_float(raw.get("total")),
            "arcjet_flag": arcjet
                if isinstance(arcjet, bool) else None,
            "provenance": _prov(
                "magnetometer_3day", now, evidence)})
    if not rows:
        raise ValueError(
            "magnetometer 3day rung returned "
            "no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    totals = [r["total"] for r in rows
              if r["total"] is not None]
    return {
        "ok": True, "action": "magnetometer_3day",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_total_derived":
            max(totals) if totals else None,
        "mean_total_derived": (
            sum(totals) / len(totals)
            if totals else None),
        "arcjet_rows_derived": sum(
            1 for r in rows if r["arcjet_flag"] is True),
        "rows": page,
        "note": "GOES primary magnetometer field "
                "(He/Hp/Hn/total) 3-day series as "
                "published by SWPC; null field values, "
                "a non-int satellite and a non-bool "
                "arcjet_flag stay null; maximum/mean "
                "total and arcjet-flag row count are "
                "derived here and labelled derived",
        "provenance": _prov(
            "magnetometer_3day", now, evidence)}


def _differential_proton_flux_secondary(
        limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/differential-protons-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "differential proton flux secondary rung "
            "returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        yaw = raw.get("yaw_flip")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "channel": raw.get("channel")
                if isinstance(raw.get("channel"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "yaw_flip": yaw
                if isinstance(yaw, int)
                and not isinstance(yaw, bool)
                else None,
            "provenance": _prov(
                "differential_proton_flux_secondary",
                now, evidence)})
    if not rows:
        raise ValueError(
            "differential proton flux secondary rung "
            "returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["channel"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True,
        "action": "differential_proton_flux_secondary",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "channels_derived": sorted({
            r["channel"] for r in rows if r["channel"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES secondary differential proton "
                "flux by energy channel, 1-day series "
                "as published by SWPC; null flux, a "
                "non-int satellite/yaw_flip and a "
                "non-str energy/channel stay null; "
                "maximum flux and energy/channel lists "
                "are derived here and labelled "
                "derived; differential flux is not "
                "integral flux",
        "provenance": _prov(
            "differential_proton_flux_secondary",
            now, evidence)}

def _magnetometer_secondary_3day(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/magnetometers-3-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "magnetometer secondary 3day rung "
            "returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        arcjet = raw.get("arcjet_flag")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "he": _to_float(raw.get("He")),
            "hp": _to_float(raw.get("Hp")),
            "hn": _to_float(raw.get("Hn")),
            "total": _to_float(raw.get("total")),
            "arcjet_flag": arcjet
                if isinstance(arcjet, bool) else None,
            "provenance": _prov(
                "magnetometer_secondary_3day",
                now, evidence)})
    if not rows:
        raise ValueError(
            "magnetometer secondary 3day rung "
            "returned no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    totals = [r["total"] for r in rows
              if r["total"] is not None]
    return {
        "ok": True,
        "action": "magnetometer_secondary_3day",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_total_derived":
            max(totals) if totals else None,
        "mean_total_derived": (
            sum(totals) / len(totals)
            if totals else None),
        "arcjet_rows_derived": sum(
            1 for r in rows if r["arcjet_flag"] is True),
        "rows": page,
        "note": "GOES secondary magnetometer field "
                "(He/Hp/Hn/total) 3-day series as "
                "published by SWPC; null field values, "
                "a non-int satellite and a non-bool "
                "arcjet_flag stay null; maximum/mean "
                "total and arcjet-flag row count are "
                "derived here and labelled derived; "
                "the secondary satellite is a "
                "cross-check, not the primary series",
        "provenance": _prov(
            "magnetometer_secondary_3day",
            now, evidence)}


def _proton_flux_secondary_3day(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/integral-protons-3-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "proton flux secondary 3day rung "
            "returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "proton_flux_secondary_3day",
                now, evidence)})
    if not rows:
        raise ValueError(
            "proton flux secondary 3day rung "
            "returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "proton_flux_secondary_3day",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "s1_threshold_rows_derived": sum(
            1 for r in rows
            if r["energy"] == ">=10 MeV"
            and r["flux"] is not None and r["flux"] >= 10),
        "rows": page,
        "note": "GOES secondary integral proton flux "
                "by energy channel, 3-day series as "
                "published by SWPC; a null flux and a "
                "non-int satellite stay null; maximum, "
                "energy list and the >=10 MeV >=10 pfu "
                "S1-threshold row count are derived "
                "here and labelled derived; the "
                "secondary satellite is a cross-check, "
                "not the primary series, and an "
                "S-scale event is not declared here",
        "provenance": _prov(
            "proton_flux_secondary_3day",
            now, evidence)}


def _differential_electron_flux_secondary(
        limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/differential-electrons-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "differential electron flux secondary "
            "rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "differential_electron_flux_secondary",
                now, evidence)})
    if not rows:
        raise ValueError(
            "differential electron flux secondary "
            "rung returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True,
        "action": "differential_electron_flux_secondary",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES secondary differential electron "
                "flux by energy, 1-day series as "
                "published by SWPC; null flux, a "
                "non-int satellite and a non-str "
                "energy stay null; maximum flux and "
                "energy list are derived here and "
                "labelled derived; the secondary "
                "satellite is a cross-check and "
                "differential flux is not integral flux",
        "provenance": _prov(
            "differential_electron_flux_secondary",
            now, evidence)}


def _electron_flux_secondary_3day(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/integral-electrons-3-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "electron flux secondary 3day rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "electron_flux_secondary_3day", now, evidence)})
    if not rows:
        raise ValueError(
            "electron flux secondary 3day rung returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "electron_flux_secondary_3day",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES secondary integral electron flux by energy channel, 3-day series as published by SWPC; a null flux, a non-int satellite and a non-str energy stay null; maximum flux and energy list are derived here and labelled derived; the secondary satellite is a cross-check, not the primary series",
        "provenance": _prov(
            "electron_flux_secondary_3day", now, evidence)}



def _differential_electron_flux_secondary_3day(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/differential-electrons-3-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "differential electron flux secondary 3day rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "differential_electron_flux_secondary_3day", now, evidence)})
    if not rows:
        raise ValueError(
            "differential electron flux secondary 3day rung returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "differential_electron_flux_secondary_3day",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES secondary differential electron flux by energy, 3-day series as published by SWPC; null flux, a non-int satellite and a non-str energy stay null; maximum flux and energy list are derived here and labelled derived; the secondary satellite is a cross-check and differential flux is not integral flux",
        "provenance": _prov(
            "differential_electron_flux_secondary_3day", now, evidence)}


def _xray_flares_7day_secondary(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/secondary/"
        "xray-flares-7-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "xray flares 7day secondary rung returned no flares")
    rows = []
    skipped_malformed = 0
    by_class_letter = {}
    for raw in data:
        if not isinstance(raw, dict):
            skipped_malformed += 1
            continue
        begin = _parse_utc(raw.get("begin_time"))
        end = _parse_utc(raw.get("end_time"))
        satellite = raw.get("satellite")
        max_class = raw.get("max_class") \
            if isinstance(raw.get("max_class"), str) \
            else None
        if max_class:
            letter = max_class[0].upper()
            by_class_letter[letter] = \
                by_class_letter.get(letter, 0) + 1
        rows.append({
            "time_tag": raw.get("time_tag")
                if isinstance(raw.get("time_tag"), str)
                else None,
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "begin_time": raw.get("begin_time")
                if isinstance(raw.get("begin_time"), str)
                else None,
            "begin_class": raw.get("begin_class")
                if isinstance(raw.get("begin_class"), str)
                else None,
            "max_time": raw.get("max_time")
                if isinstance(raw.get("max_time"), str)
                else None,
            "max_class": max_class,
            "max_xrlong": _to_float(raw.get("max_xrlong")),
            "max_ratio": _to_float(raw.get("max_ratio")),
            "end_time": raw.get("end_time")
                if isinstance(raw.get("end_time"), str)
                else None,
            "end_class": raw.get("end_class")
                if isinstance(raw.get("end_class"), str)
                else None,
            "duration_minutes_derived": (
                (end - begin).total_seconds() / 60.0
                if begin is not None and end is not None
                and end >= begin else None),
            "provenance": _prov("xray_flares_7day_secondary", now,
                                evidence)})
    if not rows:
        raise ValueError(
            "xray flares 7day secondary rung returned no flares")
    rows.sort(key=lambda r: r["begin_time"] or "")
    matched = len(rows)
    page = rows[-limit:] if matched > limit else rows
    fluxes = [r["max_xrlong"] for r in rows
              if r["max_xrlong"] is not None]
    return {
        "ok": True, "action": "xray_flares_7day_secondary",
        "count": len(page), "matched_flares": matched,
        "page_cap": limit,
        "more_named": matched > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "by_max_class_letter_derived": dict(
            sorted(by_class_letter.items())),
        "max_xrlong_derived": max(fluxes) if fluxes else None,
        "flares": page,
        "note": "GOES secondary 7-day X-ray flare events "
                "classes and times as published by SWPC; "
                "a non-int satellite and null max_ratio "
                "stay null, never coerced; duration, "
                "class-letter counts and maximum flux "
                "are derived here and labelled derived; the "
                "secondary satellite is a cross-check, "
                "not the primary series",
        "provenance": _prov("xray_flares_7day_secondary", now,
                            evidence)}




def _sentry_impacts(limit, fetch, now, evidence):
    data = fetch("https://ssd-api.jpl.nasa.gov/sentry.api")
    raw_rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError("sentry impacts rung returned no table")
    rows = []
    skipped_malformed = 0
    for raw in raw_rows:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("des"), str):
            skipped_malformed += 1
            continue
        n_imp = raw.get("n_imp")
        rows.append({
            "des": raw["des"],
            "fullname": raw.get("fullname")
                if isinstance(raw.get("fullname"), str) else None,
            "id": raw.get("id")
                if isinstance(raw.get("id"), str) else None,
            "diameter": _to_float(raw.get("diameter")),
            "h": _to_float(raw.get("h")),
            "ip": _to_float(raw.get("ip")),
            "ps_cum": _to_float(raw.get("ps_cum")),
            "ps_max": _to_float(raw.get("ps_max")),
            "ts_max": _to_float(raw.get("ts_max")),
            "v_inf": _to_float(raw.get("v_inf")),
            "n_imp": n_imp if isinstance(n_imp, int)
                and not isinstance(n_imp, bool) else None,
            "range": raw.get("range")
                if isinstance(raw.get("range"), str) else None,
            "last_obs": raw.get("last_obs")
                if isinstance(raw.get("last_obs"), str) else None,
            "provenance": _prov(
                "sentry_impacts", now, evidence)})
    if not rows:
        raise ValueError("sentry impacts rung returned no table")
    rows.sort(key=lambda r: (r["ip"] is not None, r["ip"] or 0.0),
              reverse=True)
    page = rows[:limit]
    ips = [r["ip"] for r in rows if r["ip"] is not None]
    ps = [r["ps_cum"] for r in rows if r["ps_cum"] is not None]
    return {
        "ok": True, "action": "sentry_impacts",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "ordering_derived": "ip_descending",
        "max_ip_derived": max(ips) if ips else None,
        "max_ps_cum_derived": max(ps) if ps else None,
        "rows": page,
        "note": "NASA/JPL Sentry impact-monitoring table as "
                "published; null and non-numeric fields stay "
                "null; ordering by impact probability and "
                "maxima are derived here and labelled derived; "
                "a published probability is not a predicted "
                "impact",
        "provenance": _prov("sentry_impacts", now, evidence)}


def _scout_neocp(limit, fetch, now, evidence):
    data = fetch("https://ssd-api.jpl.nasa.gov/scout.api")
    raw_rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError("scout neocp rung returned no table")
    rows = []
    skipped_malformed = 0
    for raw in raw_rows:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("objectName"), str):
            skipped_malformed += 1
            continue
        def _int_or_none(key):
            v = raw.get(key)
            return v if isinstance(v, int) \
                and not isinstance(v, bool) else None
        rows.append({
            "objectName": raw["objectName"],
            "neoScore": _int_or_none("neoScore"),
            "phaScore": _int_or_none("phaScore"),
            "rating": _int_or_none("rating"),
            "nObs": _int_or_none("nObs"),
            "H": _to_float(raw.get("H")),
            "Vmag": _to_float(raw.get("Vmag")),
            "caDist": _to_float(raw.get("caDist")),
            "moid": _to_float(raw.get("moid")),
            "arc": _to_float(raw.get("arc")),
            "elong": _to_float(raw.get("elong")),
            "rate": _to_float(raw.get("rate")),
            "vInf": _to_float(raw.get("vInf")),
            "ra": raw.get("ra")
                if isinstance(raw.get("ra"), str) else None,
            "dec": raw.get("dec")
                if isinstance(raw.get("dec"), str) else None,
            "lastRun": raw.get("lastRun")
                if isinstance(raw.get("lastRun"), str) else None,
            "tEphem": raw.get("tEphem")
                if isinstance(raw.get("tEphem"), str) else None,
            "provenance": _prov("scout_neocp", now, evidence)})
    if not rows:
        raise ValueError("scout neocp rung returned no table")
    rows.sort(key=lambda r: (r["neoScore"] or 0,
                             r["phaScore"] or 0), reverse=True)
    page = rows[:limit]
    neo = [r["neoScore"] for r in rows if r["neoScore"] is not None]
    pha = [r["phaScore"] for r in rows if r["phaScore"] is not None]
    return {
        "ok": True, "action": "scout_neocp",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "ordering_derived": "neo_score_then_pha_score_descending",
        "max_neo_score_derived": max(neo) if neo else None,
        "max_pha_score_derived": max(pha) if pha else None,
        "rows": page,
        "note": "NASA/JPL Scout NEOCP candidate table as "
                "published; null rating, vInf and caDist stay "
                "null; ordering and score maxima are derived "
                "here and labelled derived; candidates are "
                "unconfirmed, not catalogued asteroids",
        "provenance": _prov("scout_neocp", now, evidence)}


def _sunspot_report(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/"
        "sunspot_report.json")
    if not isinstance(data, list) or not data:
        raise ValueError("sunspot report rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        def _int_or_none(key):
            v = raw.get(key)
            return v if isinstance(v, int) \
                and not isinstance(v, bool) else None
        rows.append({
            "time_tag": raw["time_tag"],
            "observatory": raw.get("Observatory")
                if isinstance(raw.get("Observatory"), str) else None,
            "region": _int_or_none("Region"),
            "latitude": _to_float(raw.get("Latitude")),
            "longitude": _to_float(raw.get("Longitude")),
            "location": raw.get("Location")
                if isinstance(raw.get("Location"), str) else None,
            "area": _to_float(raw.get("Area")),
            "numspot": _int_or_none("Numspot"),
            "spotclass": raw.get("Spotclass")
                if isinstance(raw.get("Spotclass"), str) else None,
            "magclass": raw.get("Magclass")
                if isinstance(raw.get("Magclass"), str) else None,
            "quality": _int_or_none("Quality"),
            "type": raw.get("Type")
                if isinstance(raw.get("Type"), str) else None,
            "provenance": _prov(
                "sunspot_report", now, evidence)})
    if not rows:
        raise ValueError("sunspot report rung returned no rows")
    rows.sort(key=lambda r: r["time_tag"], reverse=True)
    page = rows[:limit]
    areas = [r["area"] for r in rows if r["area"] is not None]
    return {
        "ok": True, "action": "sunspot_report",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[0] if page else None,
        "regions_derived": sorted({
            r["region"] for r in rows if r["region"] is not None}),
        "observatories_derived": sorted({
            r["observatory"] for r in rows if r["observatory"]}),
        "max_area_derived": max(areas) if areas else None,
        "rows": page,
        "note": "NOAA SWPC sunspot station reports as "
                "published; null and non-numeric fields stay "
                "null; region and observatory lists and "
                "maximum area are derived here and labelled "
                "derived; station reports are not a "
                "consolidated region catalog",
        "provenance": _prov("sunspot_report", now, evidence)}


def _xray_flux_6hour(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "primary/xrays-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "xray flux 6hour rung returned "
            "no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "observed_flux": _to_float(
                raw.get("observed_flux")),
            "electron_correction": _to_float(
                raw.get("electron_correction")),
            "provenance": _prov(
                "xray_flux_6hour", now, evidence)})
    if not rows:
        raise ValueError(
            "xray flux 6hour rung returned "
            "no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "xray_flux_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES primary X-ray flux by energy "
                "band, 6-hour series as published by "
                "SWPC; null flux/observed_flux/"
                "electron_correction and a non-int "
                "satellite stay null; maximum flux and "
                "energy list are derived here and "
                "labelled derived; a flare class is "
                "not declared here",
        "provenance": _prov(
            "xray_flux_6hour", now, evidence)}

def _proton_flux_6hour(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "integral-protons-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "proton flux 6hour rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "proton_flux_6hour", now, evidence)})
    if not rows:
        raise ValueError(
            "proton flux 6hour rung returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "proton_flux_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "s1_threshold_rows_derived": sum(
            1 for r in rows
            if r["energy"] == ">=10 MeV"
            and r["flux"] is not None and r["flux"] >= 10),
        "rows": page,
        "note": "GOES primary integral proton flux by "
                "energy channel, 6-hour series as "
                "published by SWPC; a null flux and a "
                "non-int satellite stay null; maximum, "
                "energy list and the >=10 MeV >=10 pfu "
                "S1-threshold row count are derived "
                "here and labelled derived; an S-scale "
                "event is not declared here",
        "provenance": _prov(
            "proton_flux_6hour", now, evidence)}


def _magnetometer_6hour(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "primary/magnetometers-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "magnetometer 6hour rung returned "
            "no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        arcjet = raw.get("arcjet_flag")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "he": _to_float(raw.get("He")),
            "hp": _to_float(raw.get("Hp")),
            "hn": _to_float(raw.get("Hn")),
            "total": _to_float(raw.get("total")),
            "arcjet_flag": arcjet
                if isinstance(arcjet, bool) else None,
            "provenance": _prov(
                "magnetometer_6hour", now, evidence)})
    if not rows:
        raise ValueError(
            "magnetometer 6hour rung returned "
            "no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    totals = [r["total"] for r in rows
              if r["total"] is not None]
    return {
        "ok": True, "action": "magnetometer_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_total_derived":
            max(totals) if totals else None,
        "mean_total_derived": (
            sum(totals) / len(totals)
            if totals else None),
        "arcjet_rows_derived": sum(
            1 for r in rows if r["arcjet_flag"] is True),
        "rows": page,
        "note": "GOES primary magnetometer field "
                "(He/Hp/Hn/total) 6-hour series as "
                "published by SWPC; null field values, "
                "a non-int satellite and a non-bool "
                "arcjet_flag stay null; maximum/mean "
                "total and arcjet-flag row count are "
                "derived here and labelled derived",
        "provenance": _prov(
            "magnetometer_6hour", now, evidence)}


def _electron_flux_6hour(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/primary/"
        "integral-electrons-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "electron flux 6hour rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "electron_flux_6hour", now, evidence)})
    if not rows:
        raise ValueError(
            "electron flux 6hour rung returned no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "electron_flux_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows_ge_1000_pfu_derived": sum(
            1 for f in fluxes if f >= 1000),
        "rows": page,
        "note": "GOES primary integral electron flux "
                "(>=2 MeV) 6-hour series as published by "
                "SWPC; a null flux stays null; maximum "
                "and >=1000 pfu count are derived here "
                "and labelled derived; charging risk "
                "is not assessed here",
        "provenance": _prov(
            "electron_flux_6hour", now, evidence)}


def _differential_electron_flux_6hour(
        limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "primary/differential-electrons-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "differential electron flux 6hour rung "
            "returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "differential_electron_flux_6hour",
                now, evidence)})
    if not rows:
        raise ValueError(
            "differential electron flux 6hour rung "
            "returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True,
        "action": "differential_electron_flux_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES primary differential electron "
                "flux by energy, 6-hour series as "
                "published by SWPC; null flux, a "
                "non-int satellite and a non-str "
                "energy stay null; maximum flux and "
                "energy list are derived here and "
                "labelled derived; differential flux "
                "is not integral flux",
        "provenance": _prov(
            "differential_electron_flux_6hour",
            now, evidence)}


def _differential_proton_flux_6hour(
        limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "primary/differential-protons-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "differential proton flux 6hour rung "
            "returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        yaw = raw.get("yaw_flip")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "channel": raw.get("channel")
                if isinstance(raw.get("channel"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "yaw_flip": yaw
                if isinstance(yaw, int)
                and not isinstance(yaw, bool)
                else None,
            "provenance": _prov(
                "differential_proton_flux_6hour",
                now, evidence)})
    if not rows:
        raise ValueError(
            "differential proton flux 6hour rung "
            "returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["channel"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True,
        "action": "differential_proton_flux_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "channels_derived": sorted({
            r["channel"] for r in rows if r["channel"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES primary differential proton "
                "flux by energy channel, 6-hour series "
                "as published by SWPC; null flux, a "
                "non-int satellite/yaw_flip and a "
                "non-str energy/channel stay null; "
                "maximum flux and energy/channel lists "
                "are derived here and labelled "
                "derived; differential flux is not "
                "integral flux",
        "provenance": _prov(
            "differential_proton_flux_6hour",
            now, evidence)}

def _electron_flux_secondary_6hour(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/secondary/"
        "integral-electrons-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "electron flux 6hour secondary rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "electron_flux_secondary_6hour", now, evidence)})
    if not rows:
        raise ValueError(
            "electron flux 6hour secondary rung returned no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "electron_flux_secondary_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows_ge_1000_pfu_derived": sum(
            1 for f in fluxes if f >= 1000),
        "rows": page,
        "note": "GOES secondary integral electron flux "
                "(>=2 MeV) 6-hour series as published by "
                "SWPC; a null flux stays null; maximum "
                "and >=1000 pfu count are derived here "
                "and labelled derived; charging risk "
                "is not assessed here",
        "provenance": _prov(
            "electron_flux_secondary_6hour", now, evidence)}


def _proton_flux_secondary_6hour(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/secondary/"
        "integral-protons-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "proton flux 6hour secondary rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "proton_flux_secondary_6hour", now, evidence)})
    if not rows:
        raise ValueError(
            "proton flux 6hour secondary rung returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "proton_flux_secondary_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "s1_threshold_rows_derived": sum(
            1 for r in rows
            if r["energy"] == ">=10 MeV"
            and r["flux"] is not None and r["flux"] >= 10),
        "rows": page,
        "note": "GOES secondary integral proton flux by "
                "energy channel, 6-hour series as "
                "published by SWPC; a null flux and a "
                "non-int satellite stay null; maximum, "
                "energy list and the >=10 MeV >=10 pfu "
                "S1-threshold row count are derived "
                "here and labelled derived; an S-scale "
                "event is not declared here",
        "provenance": _prov(
            "proton_flux_secondary_6hour", now, evidence)}


def _magnetometer_secondary_6hour(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/magnetometers-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "magnetometer 6hour secondary rung returned "
            "no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        arcjet = raw.get("arcjet_flag")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "he": _to_float(raw.get("He")),
            "hp": _to_float(raw.get("Hp")),
            "hn": _to_float(raw.get("Hn")),
            "total": _to_float(raw.get("total")),
            "arcjet_flag": arcjet
                if isinstance(arcjet, bool) else None,
            "provenance": _prov(
                "magnetometer_secondary_6hour", now, evidence)})
    if not rows:
        raise ValueError(
            "magnetometer 6hour secondary rung returned "
            "no series")
    rows.sort(key=lambda r: r["time_tag"])
    page = rows[-limit:]
    totals = [r["total"] for r in rows
              if r["total"] is not None]
    return {
        "ok": True, "action": "magnetometer_secondary_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_total_derived":
            max(totals) if totals else None,
        "mean_total_derived": (
            sum(totals) / len(totals)
            if totals else None),
        "arcjet_rows_derived": sum(
            1 for r in rows if r["arcjet_flag"] is True),
        "rows": page,
        "note": "GOES secondary magnetometer field "
                "(He/Hp/Hn/total) 6-hour series as "
                "published by SWPC; null field values, "
                "a non-int satellite and a non-bool "
                "arcjet_flag stay null; maximum/mean "
                "total and arcjet-flag row count are "
                "derived here and labelled derived",
        "provenance": _prov(
            "magnetometer_secondary_6hour", now, evidence)}


def _differential_electron_flux_secondary_6hour(
        limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/differential-electrons-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "differential electron flux 6hour secondary rung "
            "returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "provenance": _prov(
                "differential_electron_flux_secondary_6hour",
                now, evidence)})
    if not rows:
        raise ValueError(
            "differential electron flux 6hour secondary rung "
            "returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True,
        "action": "differential_electron_flux_secondary_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES secondary differential electron "
                "flux by energy, 6-hour series as "
                "published by SWPC; null flux, a "
                "non-int satellite and a non-str "
                "energy stay null; maximum flux and "
                "energy list are derived here and "
                "labelled derived; secondary cross-check, "
                "not primary; differential flux "
                "is not integral flux",
        "provenance": _prov(
            "differential_electron_flux_secondary_6hour",
            now, evidence)}


def _differential_proton_flux_secondary_6hour(
        limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/differential-protons-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "differential proton flux 6hour secondary rung "
            "returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        yaw = raw.get("yaw_flip")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "channel": raw.get("channel")
                if isinstance(raw.get("channel"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "yaw_flip": yaw
                if isinstance(yaw, int)
                and not isinstance(yaw, bool)
                else None,
            "provenance": _prov(
                "differential_proton_flux_secondary_6hour",
                now, evidence)})
    if not rows:
        raise ValueError(
            "differential proton flux 6hour secondary rung "
            "returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["channel"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True,
        "action": "differential_proton_flux_secondary_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "channels_derived": sorted({
            r["channel"] for r in rows if r["channel"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES secondary differential proton "
                "flux by energy channel, 6-hour series "
                "as published by SWPC; null flux, a "
                "non-int satellite/yaw_flip and a "
                "non-str energy/channel stay null; "
                "maximum flux and energy/channel lists "
                "are derived here and labelled "
                "derived; secondary cross-check, not "
                "primary; differential flux is not "
                "integral flux",
        "provenance": _prov(
            "differential_proton_flux_secondary_6hour",
            now, evidence)}

def _xray_flux_secondary_6hour(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "secondary/xrays-6-hour.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "xray flux 6hour secondary rung returned "
            "no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "observed_flux": _to_float(
                raw.get("observed_flux")),
            "electron_correction": _to_float(
                raw.get("electron_correction")),
            "provenance": _prov(
                "xray_flux_secondary_6hour", now, evidence)})
    if not rows:
        raise ValueError(
            "xray flux 6hour secondary rung returned "
            "no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "xray_flux_secondary_6hour",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES secondary X-ray flux by energy "
                "band, 6-hour series as published by "
                "SWPC; null flux/observed_flux/"
                "electron_correction and a non-int "
                "satellite stay null; maximum flux and "
                "energy list are derived here and "
                "labelled derived; secondary cross-check, "
                "not primary; a flare class is "
                "not declared here",
        "provenance": _prov(
            "xray_flux_secondary_6hour", now, evidence)}

def _rtsw_ephemerides(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/rtsw/"
        "rtsw_ephemerides_1h.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "rtsw ephemerides rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        active = raw.get("active")
        cadence = raw.get("cadence")
        rows.append({
            "time_tag": raw["time_tag"],
            "active": active
                if isinstance(active, bool) else None,
            "source": raw.get("source")
                if isinstance(raw.get("source"), str)
                and raw.get("source") else None,
            "cadence_s": cadence
                if isinstance(cadence, int)
                and not isinstance(cadence, bool)
                else None,
            "x_gci_km": _to_float(raw.get("x_gci")),
            "y_gci_km": _to_float(raw.get("y_gci")),
            "z_gci_km": _to_float(raw.get("z_gci")),
            "vx_gci_km_s": _to_float(raw.get("vx_gci")),
            "vy_gci_km_s": _to_float(raw.get("vy_gci")),
            "vz_gci_km_s": _to_float(raw.get("vz_gci")),
            "x_gse_km": _to_float(raw.get("x_gse")),
            "y_gse_km": _to_float(raw.get("y_gse")),
            "z_gse_km": _to_float(raw.get("z_gse")),
            "vx_gse_km_s": _to_float(raw.get("vx_gse")),
            "vy_gse_km_s": _to_float(raw.get("vy_gse")),
            "vz_gse_km_s": _to_float(raw.get("vz_gse")),
            "provenance": _prov(
                "rtsw_ephemerides", now, evidence)})
    if not rows:
        raise ValueError(
            "rtsw ephemerides rung returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["source"] or ""))
    page = rows[-limit:]
    return {
        "ok": True, "action": "rtsw_ephemerides",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "active_rows_derived": sum(
            1 for r in rows if r["active"] is True),
        "sources_derived": sorted({
            r["source"] for r in rows if r["source"]}),
        "rows": page,
        "note": "NOAA SWPC RTSW ephemerides 1-hour "
                "series as published; null position/"
                "velocity components, a non-bool "
                "active flag and a non-int cadence "
                "stay null; active-row count and "
                "source list are derived here and "
                "labelled derived; ephemeris position "
                "is not solar-wind plasma or "
                "magnetic-field measurement",
        "provenance": _prov(
            "rtsw_ephemerides", now, evidence)}


def _tracked_satellites(limit, fetch, now, evidence):
    data = fetch("https://api.wheretheiss.at/v1/satellites")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "tracked satellites rung returned no list")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("name"), str):
            skipped_malformed += 1
            continue
        sat_id = raw.get("id")
        rows.append({
            "name": raw["name"],
            "norad_id": sat_id
                if isinstance(sat_id, int)
                and not isinstance(sat_id, bool)
                else None,
            "provenance": _prov(
                "tracked_satellites", now, evidence)})
    if not rows:
        raise ValueError(
            "tracked satellites rung returned no list")
    page = rows[:limit]
    return {
        "ok": True, "action": "tracked_satellites",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "norad_ids_derived": [
            r["norad_id"] for r in rows
            if r["norad_id"] is not None],
        "rows": page,
        "note": "wheretheiss.at tracked-satellite list "
                "as published; a non-int id stays "
                "null; the id list is derived here "
                "and labelled derived; this is what "
                "that rung tracks, not the full "
                "satellite catalog",
        "provenance": _prov(
            "tracked_satellites", now, evidence)}


def _coordinates_lookup(latitude, longitude, fetch, now,
                        evidence):
    data = fetch(
        "https://api.wheretheiss.at/v1/coordinates/"
        f"{latitude},{longitude}")
    if not isinstance(data, dict) or not data:
        raise ValueError(
            "coordinates lookup rung returned no record")
    def _s(key):
        value = data.get(key)
        return value if isinstance(value, str) \
            and value else None
    row = {
        "latitude": _to_float(data.get("latitude")),
        "longitude": _to_float(data.get("longitude")),
        "timezone_id": _s("timezone_id"),
        "utc_offset_hours": _to_float(data.get("offset")),
        "country_code": _s("country_code"),
        "map_url": _s("map_url"),
        "provenance": _prov(
            "coordinates_lookup", now, evidence)}
    return {
        "ok": True, "action": "coordinates_lookup",
        "count": 1, "matched_rows": 1,
        "skipped_malformed_rows": 0,
        "latest": row,
        "hemisphere_derived": (
            "north" if latitude > 0 else
            "south" if latitude < 0 else "equator"),
        "rows": [row],
        "note": "wheretheiss.at coordinates lookup as "
                "published; null fields stay null; "
                "hemisphere is derived here and "
                "labelled derived; a timezone/country "
                "lookup is not an observing forecast",
        "provenance": _prov(
            "coordinates_lookup", now, evidence)}


def _satellite_catalog_entry(norad_id, fetch, now, evidence):
    data = fetch(
        "https://celestrak.org/satcat/records.php"
        f"?CATNR={norad_id}&FORMAT=JSON")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "satellite catalog rung returned no record "
            f"for NORAD id {norad_id}")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("OBJECT_NAME"), str) \
                or not raw.get("OBJECT_NAME"):
            skipped_malformed += 1
            continue
        def _s(key):
            value = raw.get(key)
            return value if isinstance(value, str) \
                and value else None
        cat_id = raw.get("NORAD_CAT_ID")
        decay = _s("DECAY_DATE")
        rows.append({
            "object_name": raw["OBJECT_NAME"],
            "object_id": _s("OBJECT_ID"),
            "norad_id": cat_id
                if isinstance(cat_id, int)
                and not isinstance(cat_id, bool)
                else None,
            "object_type": _s("OBJECT_TYPE"),
            "ops_status_code": _s("OPS_STATUS_CODE"),
            "owner": _s("OWNER"),
            "launch_date": _s("LAUNCH_DATE"),
            "launch_site": _s("LAUNCH_SITE"),
            "decay_date": decay,
            "period_min": _to_float(raw.get("PERIOD")),
            "inclination_deg": _to_float(
                raw.get("INCLINATION")),
            "apogee_km": _to_float(raw.get("APOGEE")),
            "perigee_km": _to_float(raw.get("PERIGEE")),
            "rcs_m2": _to_float(raw.get("RCS")),
            "orbit_center": _s("ORBIT_CENTER"),
            "orbit_type": _s("ORBIT_TYPE"),
            "decayed_derived": decay is not None,
            "provenance": _prov(
                "satellite_catalog_entry", now, evidence)})
    if not rows:
        raise ValueError(
            "satellite catalog rung returned no record "
            f"for NORAD id {norad_id}")
    return {
        "ok": True, "action": "satellite_catalog_entry",
        "count": len(rows), "matched_rows": len(rows),
        "page_cap": 1,
        "more_named": False,
        "skipped_malformed_rows": skipped_malformed,
        "latest": rows[0],
        "rows": rows,
        "note": "CelesTrak SATCAT catalog record as "
                "published; empty strings and "
                "non-numeric fields stay null; the "
                "decayed flag is derived here and "
                "labelled derived; a catalog record "
                "is not a live position or pass "
                "prediction",
        "provenance": _prov(
            "satellite_catalog_entry", now, evidence)}


def _solar_edited_events(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/"
        "edited_events.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "solar edited events rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("begin_datetime"), str):
            skipped_malformed += 1
            continue
        def _s(key):
            value = raw.get(key)
            return value if isinstance(value, str) \
                and value else None
        coded = raw.get("coded_type")
        rows.append({
            "begin_datetime": raw["begin_datetime"],
            "max_datetime": _s("max_datetime"),
            "end_datetime": _s("end_datetime"),
            "observatory": _s("observatory"),
            "quality": _s("quality"),
            "type": _s("type"),
            "coded_type": coded
                if isinstance(coded, int)
                and not isinstance(coded, bool)
                else None,
            "location": _s("location"),
            "frequency": _s("frequency"),
            "particulars1": _s("particulars1"),
            "particulars2": _s("particulars2"),
            "particulars3": _s("particulars3"),
            "provenance": _prov(
                "solar_edited_events", now, evidence)})
    if not rows:
        raise ValueError(
            "solar edited events rung returned no series")
    rows.sort(key=lambda r: r["begin_datetime"])
    page = rows[-limit:]
    type_counts = {}
    for r in rows:
        if r["type"]:
            type_counts[r["type"]] = \
                type_counts.get(r["type"], 0) + 1
    return {
        "ok": True, "action": "solar_edited_events",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "type_counts_derived": type_counts,
        "rows": page,
        "note": "NOAA SWPC edited solar events as "
                "published; empty strings stay null; "
                "type counts are derived here and "
                "labelled derived; an edited event "
                "report is not a flare forecast",
        "provenance": _prov(
            "solar_edited_events", now, evidence)}


def _small_body_query(limit, fetch, now, evidence):
    data = fetch(
        "https://ssd-api.jpl.nasa.gov/sbdb_query.api"
        f"?fields=full_name,pdes,class&limit={limit}")
    if not isinstance(data, dict) \
            or not isinstance(data.get("data"), list) \
            or not data["data"]:
        raise ValueError(
            "small body query rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data["data"]:
        if not isinstance(raw, (list, tuple)) \
                or len(raw) < 3:
            skipped_malformed += 1
            continue
        def _s(value):
            return value.strip() \
                if isinstance(value, str) \
                and value.strip() else None
        rows.append({
            "full_name": _s(raw[0]),
            "primary_designation": _s(raw[1]),
            "orbit_class": _s(raw[2]),
            "provenance": _prov(
                "small_body_query", now, evidence)})
    if not rows:
        raise ValueError(
            "small body query rung returned no rows")
    total = data.get("count")
    class_counts = {}
    for r in rows:
        if r["orbit_class"]:
            class_counts[r["orbit_class"]] = \
                class_counts.get(r["orbit_class"], 0) + 1
    return {
        "ok": True, "action": "small_body_query",
        "count": len(rows),
        "matched_rows": total
            if isinstance(total, int)
            and not isinstance(total, bool) else None,
        "page_cap": limit,
        "more_named": isinstance(total, int)
            and not isinstance(total, bool)
            and total > len(rows),
        "skipped_malformed_rows": skipped_malformed,
        "latest": rows[-1] if rows else None,
        "class_counts_derived": class_counts,
        "rows": rows,
        "note": "NASA/JPL SBDB query page as "
                "published; empty fields stay null; "
                "class counts on the page are derived "
                "here and labelled derived, and the "
                "published total count is not the "
                "page size; a catalog query page is "
                "not a close-approach forecast",
        "provenance": _prov(
            "small_body_query", now, evidence)}


def _satellite_positions(norad_id, fetch, now, evidence):
    stamps = f"{int(now) - 3600},{int(now)}"
    data = fetch(
        "https://api.wheretheiss.at/v1/satellites/"
        f"{norad_id}/positions?timestamps={stamps}"
        "&units=kilometers")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "satellite positions rung returned no rows "
            f"for NORAD id {norad_id}")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("name"), str) or not raw.get("name"):
            skipped_malformed += 1
            continue
        cat_id = raw.get("id")
        stamp = raw.get("timestamp")
        rows.append({
            "name": raw["name"],
            "norad_id": cat_id
                if isinstance(cat_id, int)
                and not isinstance(cat_id, bool)
                else None,
            "latitude": _to_float(raw.get("latitude")),
            "longitude": _to_float(raw.get("longitude")),
            "altitude_km": _to_float(raw.get("altitude")),
            "velocity_kmh": _to_float(raw.get("velocity")),
            "visibility": raw.get("visibility")
                if isinstance(raw.get("visibility"), str)
                and raw.get("visibility") else None,
            "footprint_km": _to_float(raw.get("footprint")),
            "timestamp": stamp
                if isinstance(stamp, int)
                and not isinstance(stamp, bool) else None,
            "solar_lat": _to_float(raw.get("solar_lat")),
            "solar_lon": _to_float(raw.get("solar_lon")),
            "units": raw.get("units")
                if isinstance(raw.get("units"), str)
                and raw.get("units") else None,
            "provenance": _prov(
                "satellite_positions", now, evidence)})
    if not rows:
        raise ValueError(
            "satellite positions rung returned no rows "
            f"for NORAD id {norad_id}")
    rows.sort(key=lambda r: r["timestamp"] or 0)
    alt_change = None
    if len(rows) >= 2 and rows[0]["altitude_km"] is not None \
            and rows[-1]["altitude_km"] is not None:
        alt_change = round(
            rows[-1]["altitude_km"]
            - rows[0]["altitude_km"], 3)
    return {
        "ok": True, "action": "satellite_positions",
        "count": len(rows), "matched_rows": len(rows),
        "page_cap": 2, "more_named": False,
        "skipped_malformed_rows": skipped_malformed,
        "latest": rows[-1],
        "altitude_change_km_derived": alt_change,
        "rows": rows,
        "note": "wheretheiss.at positions an hour apart "
                "as published; nulls stay null; the "
                "altitude change is derived here and "
                "labelled derived; two published "
                "positions are not a pass prediction",
        "provenance": _prov(
            "satellite_positions", now, evidence)}


def _satellite_catalog_group(query, limit, fetch, now,
                             evidence):
    group = (query or "stations").strip().lower() \
        .replace("_", "-").replace(" ", "-")
    if group not in _SATELLITE_GROUPS:
        return _bad(
            "satellite_catalog_group query must be one "
            f"of {sorted(_SATELLITE_GROUPS)}, got "
            f"{query!r}; broad groups are refused "
            "named here because they can exceed the "
            "1MB rung cap")
    qs = urllib.parse.urlencode(
        {"GROUP": group, "FORMAT": "JSON"})
    data = fetch(
        f"https://celestrak.org/satcat/records.php?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "satellite catalog group rung returned "
            f"no rows for group {group}")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("OBJECT_NAME"), str) \
                or not raw.get("OBJECT_NAME"):
            skipped_malformed += 1
            continue
        def _s(key):
            value = raw.get(key)
            return value if isinstance(value, str) \
                and value else None
        cat_id = raw.get("NORAD_CAT_ID")
        decay = _s("DECAY_DATE")
        rows.append({
            "object_name": raw["OBJECT_NAME"],
            "object_id": _s("OBJECT_ID"),
            "norad_id": cat_id
                if isinstance(cat_id, int)
                and not isinstance(cat_id, bool)
                else None,
            "object_type": _s("OBJECT_TYPE"),
            "ops_status_code": _s("OPS_STATUS_CODE"),
            "owner": _s("OWNER"),
            "launch_date": _s("LAUNCH_DATE"),
            "decay_date": decay,
            "decayed_derived": decay is not None,
            "provenance": _prov(
                "satellite_catalog_group", now,
                evidence)})
    if not rows:
        raise ValueError(
            "satellite catalog group rung returned "
            f"no rows for group {group}")
    owner_counts = {}
    decayed = 0
    for r in rows:
        if r["owner"]:
            owner_counts[r["owner"]] = \
                owner_counts.get(r["owner"], 0) + 1
        if r["decayed_derived"]:
            decayed += 1
    page = rows[:limit]
    return {
        "ok": True, "action": "satellite_catalog_group",
        "group": group,
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "decayed_count_derived": decayed,
        "owner_counts_derived": owner_counts,
        "rows": page,
        "note": "CelesTrak SATCAT catalog group as "
                "published; empty strings stay null; "
                "decayed and owner counts are derived "
                "here and labelled derived; a catalog "
                "group page is not live positions",
        "provenance": _prov(
            "satellite_catalog_group", now, evidence)}


def _stellar_hosts(limit, fetch, now, evidence):
    columns = ("hostname,sy_snum,sy_pnum,st_teff,"
               "st_rad,st_mass,sy_dist")
    adql = (f"select top {limit} {columns} from "
            "stellarhosts order by sy_dist")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "stellar hosts rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("hostname"), str) \
                or not raw.get("hostname"):
            skipped_malformed += 1
            continue
        def _i(key):
            value = raw.get(key)
            return value if isinstance(value, int) \
                and not isinstance(value, bool) else None
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "hostname": raw["hostname"],
            "system_star_count": _i("sy_snum"),
            "system_planet_count": _i("sy_pnum"),
            "effective_temperature_k":
                _to_float(raw.get("st_teff")),
            "radius_solar": _to_float(raw.get("st_rad")),
            "mass_solar": _to_float(raw.get("st_mass")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "provenance": _prov(
                "stellar_hosts", now, evidence)})
    if not rows:
        raise ValueError(
            "stellar hosts rung returned no rows")
    return {
        "ok": True, "action": "stellar_hosts",
        "count": len(rows), "matched_rows": len(rows),
        "page_cap": limit, "more_named": False,
        "skipped_malformed_rows": skipped_malformed,
        "latest": rows[-1],
        "nearest_derived": rows[0]["hostname"],
        "rows": rows,
        "note": "NASA Exoplanet Archive stellarhosts "
                "nearest host stars as published; "
                "nulls stay null; light-year distance "
                "and nearest host are derived here "
                "and labelled derived; a host catalog "
                "page is not a planet census",
        "provenance": _prov(
            "stellar_hosts", now, evidence)}


_SMALL_BODY_CLASSES = frozenset({
    "IEO", "ATE", "APO", "AMO", "MCA", "IMB", "MBA",
    "HIL", "JFC", "HTC", "PAR", "HYP", "COM"})


def _xray_flux_1day(limit, fetch, now, evidence):
    data = fetch(
        "https://services.swpc.noaa.gov/json/goes/"
        "primary/xrays-1-day.json")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "xray flux 1day rung returned no series")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("time_tag"), str):
            skipped_malformed += 1
            continue
        satellite = raw.get("satellite")
        rows.append({
            "time_tag": raw["time_tag"],
            "satellite": satellite
                if isinstance(satellite, int)
                and not isinstance(satellite, bool)
                else None,
            "energy": raw.get("energy")
                if isinstance(raw.get("energy"), str)
                else None,
            "flux": _to_float(raw.get("flux")),
            "observed_flux": _to_float(
                raw.get("observed_flux")),
            "electron_correction": _to_float(
                raw.get("electron_correction")),
            "provenance": _prov(
                "xray_flux_1day", now, evidence)})
    if not rows:
        raise ValueError(
            "xray flux 1day rung returned no series")
    rows.sort(key=lambda r: (r["time_tag"],
                             r["energy"] or ""))
    page = rows[-limit:]
    fluxes = [r["flux"] for r in rows
              if r["flux"] is not None]
    return {
        "ok": True, "action": "xray_flux_1day",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "energies_derived": sorted({
            r["energy"] for r in rows if r["energy"]}),
        "max_flux_derived": max(fluxes) if fluxes else None,
        "rows": page,
        "note": "GOES primary X-ray flux by energy "
                "band, 1-day series as published by "
                "SWPC; null flux/observed_flux/"
                "electron_correction and a non-int "
                "satellite stay null; maximum flux and "
                "energy list are derived here and "
                "labelled derived; a flare class is "
                "not declared here and the 3-day "
                "series exceeds the sealed 1MB rung "
                "cap and is not claimed",
        "provenance": _prov(
            "xray_flux_1day", now, evidence)}


def _nearest_planets(limit, fetch, now, evidence):
    columns = ("pl_name,hostname,pl_orbper,pl_rade,"
               "pl_bmasse,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            "where sy_dist < 10")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "nearest planets rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "radius_earth": _to_float(raw.get("pl_rade")),
            "mass_earth": _to_float(raw.get("pl_bmasse")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(
                "nearest_planets", now, evidence)})
    if not rows:
        raise ValueError(
            "nearest planets rung returned no rows")
    rows.sort(key=lambda r: (
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": "nearest_planets",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "nearest_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                "planets within 10 pc as published; "
                "nulls stay null; rows are sorted by "
                "distance here because TAP top-N "
                "ordering is not trusted, and "
                "light-year distance and nearest "
                "planet are derived here and "
                "labelled derived; a 10 pc page is "
                "not a planet census",
        "provenance": _prov(
            "nearest_planets", now, evidence)}


def _small_body_class(query, limit, fetch, now, evidence):
    orbit_class = (query or "APO").strip().upper()
    if orbit_class not in _SMALL_BODY_CLASSES:
        return _bad(
            "small_body_class query must be one of "
            f"{sorted(_SMALL_BODY_CLASSES)}, got "
            f"{query!r}")
    qs = urllib.parse.urlencode({
        "fields": "full_name,pdes,class,diameter",
        "sb-class": orbit_class, "limit": limit})
    data = fetch(
        "https://ssd-api.jpl.nasa.gov/"
        f"sbdb_query.api?{qs}")
    if not isinstance(data, dict) \
            or not isinstance(data.get("data"), list) \
            or not data["data"]:
        raise ValueError(
            "small body class rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data["data"]:
        if not isinstance(raw, (list, tuple)) \
                or len(raw) < 4:
            skipped_malformed += 1
            continue
        def _s(value):
            return value.strip() \
                if isinstance(value, str) \
                and value.strip() else None
        rows.append({
            "full_name": _s(raw[0]),
            "primary_designation": _s(raw[1]),
            "orbit_class": _s(raw[2]),
            "diameter_km": _to_float(raw[3]),
            "provenance": _prov(
                "small_body_class", now, evidence)})
    if not rows:
        raise ValueError(
            "small body class rung returned no rows")
    total = data.get("count")
    class_counts = {}
    for r in rows:
        if r["orbit_class"]:
            class_counts[r["orbit_class"]] = \
                class_counts.get(r["orbit_class"], 0) + 1
    return {
        "ok": True, "action": "small_body_class",
        "orbit_class": orbit_class,
        "count": len(rows),
        "matched_rows": total
            if isinstance(total, int)
            and not isinstance(total, bool) else None,
        "page_cap": limit,
        "more_named": isinstance(total, int)
            and not isinstance(total, bool)
            and total > len(rows),
        "skipped_malformed_rows": skipped_malformed,
        "latest": rows[-1] if rows else None,
        "class_counts_derived": class_counts,
        "rows": rows,
        "note": "NASA/JPL SBDB orbit-class query page "
                "as published; empty fields stay "
                "null; class counts on the page are "
                "derived here and labelled derived, "
                "and the published total count is "
                "not the page size; a catalog class "
                "page is not a close-approach "
                "forecast",
        "provenance": _prov(
            "small_body_class", now, evidence)}


_SMALL_BODY_GROUPS = frozenset({"neo", "pha"})


def _temperate_planets(limit, fetch, now, evidence):
    columns = ("pl_name,hostname,pl_orbper,pl_rade,"
               "pl_eqt,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            "where pl_eqt between 200 and 320 "
            "and pl_rade < 2")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "temperate planets rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "radius_earth": _to_float(raw.get("pl_rade")),
            "equilibrium_temp_k":
                _to_float(raw.get("pl_eqt")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(
                "temperate_planets", now, evidence)})
    if not rows:
        raise ValueError(
            "temperate planets rung returned no rows")
    rows.sort(key=lambda r: (
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": "temperate_planets",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "nearest_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                "planets with equilibrium temperature "
                "200-320 K and radius under 2 Earth "
                "radii as published; nulls stay "
                "null; rows are sorted by distance "
                "here because TAP top-N ordering is "
                "not trusted, and light-year "
                "distance and nearest temperate "
                "planet are derived here and "
                "labelled derived; equilibrium "
                "temperature is not habitability "
                "and a temperate page is not a "
                "planet census",
        "provenance": _prov(
            "temperate_planets", now, evidence)}


def _multiplanet_systems(limit, fetch, now, evidence):
    columns = "hostname,sy_pnum,sy_dist"
    adql = (f"select {columns} from stellarhosts "
            "where sy_pnum >= 6")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "multiplanet systems rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("hostname"), str) \
                or not raw.get("hostname"):
            skipped_malformed += 1
            continue
        pnum = raw.get("sy_pnum")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "hostname": raw["hostname"],
            "planet_count": pnum
                if isinstance(pnum, int)
                and not isinstance(pnum, bool) else None,
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "provenance": _prov(
                "multiplanet_systems", now, evidence)})
    if not rows:
        raise ValueError(
            "multiplanet systems rung returned no rows")
    rows.sort(key=lambda r: (
        r["planet_count"] is None,
        -(r["planet_count"] or 0),
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["hostname"]))
    page = rows[:limit]
    counts = [r["planet_count"] for r in rows
              if r["planet_count"] is not None]
    return {
        "ok": True, "action": "multiplanet_systems",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_planet_count_derived":
            max(counts) if counts else None,
        "rows": page,
        "note": "NASA Exoplanet Archive stellarhosts "
                "hosts with at least 6 known planets "
                "as published; nulls stay null; "
                "rows are sorted by planet count "
                "here because TAP top-N ordering "
                "is not trusted, and maximum planet "
                "count and light-year distance are "
                "derived here and labelled "
                "derived; a known-planet count is "
                "a detection tally, not a system "
                "census",
        "provenance": _prov(
            "multiplanet_systems", now, evidence)}


def _small_body_group(query, limit, fetch, now, evidence):
    group = (query or "pha").strip().lower()
    if group not in _SMALL_BODY_GROUPS:
        return _bad(
            "small_body_group query must be one of "
            f"{sorted(_SMALL_BODY_GROUPS)}, got "
            f"{query!r}")
    qs = urllib.parse.urlencode({
        "fields": "full_name,pdes,class,diameter",
        "sb-group": group, "limit": limit})
    data = fetch(
        "https://ssd-api.jpl.nasa.gov/"
        f"sbdb_query.api?{qs}")
    if not isinstance(data, dict) \
            or not isinstance(data.get("data"), list) \
            or not data["data"]:
        raise ValueError(
            "small body group rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data["data"]:
        if not isinstance(raw, (list, tuple)) \
                or len(raw) < 4:
            skipped_malformed += 1
            continue
        def _s(value):
            return value.strip() \
                if isinstance(value, str) \
                and value.strip() else None
        rows.append({
            "full_name": _s(raw[0]),
            "primary_designation": _s(raw[1]),
            "orbit_class": _s(raw[2]),
            "diameter_km": _to_float(raw[3]),
            "provenance": _prov(
                "small_body_group", now, evidence)})
    if not rows:
        raise ValueError(
            "small body group rung returned no rows")
    total = data.get("count")
    class_counts = {}
    for r in rows:
        if r["orbit_class"]:
            class_counts[r["orbit_class"]] = \
                class_counts.get(r["orbit_class"], 0) + 1
    return {
        "ok": True, "action": "small_body_group",
        "group": group,
        "count": len(rows),
        "matched_rows": total
            if isinstance(total, int)
            and not isinstance(total, bool) else None,
        "page_cap": limit,
        "more_named": isinstance(total, int)
            and not isinstance(total, bool)
            and total > len(rows),
        "skipped_malformed_rows": skipped_malformed,
        "latest": rows[-1] if rows else None,
        "class_counts_derived": class_counts,
        "rows": rows,
        "note": "NASA/JPL SBDB small-body group "
                "query page as published (closed "
                "neo/pha allowlist; other groups "
                "rung-fail and are not claimed); "
                "empty fields stay null; class "
                "counts on the page are derived "
                "here and labelled derived, and "
                "the published total count is not "
                "the page size; a group catalog "
                "page is not a close-approach "
                "forecast and pha membership is "
                "not an impact prediction",
        "provenance": _prov(
            "small_body_group", now, evidence)}


_SMALL_BODY_KINDS = frozenset({"a", "c"})


def _hot_jupiters(limit, fetch, now, evidence):
    columns = ("pl_name,hostname,pl_orbper,pl_rade,"
               "pl_bmasse,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            "where pl_orbper < 10 and pl_rade >= 8")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "hot jupiters rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "radius_earth": _to_float(raw.get("pl_rade")),
            "mass_earth": _to_float(raw.get("pl_bmasse")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(
                "hot_jupiters", now, evidence)})
    if not rows:
        raise ValueError(
            "hot jupiters rung returned no rows")
    rows.sort(key=lambda r: (
        r["orbital_period_days"] is None,
        r["orbital_period_days"] or 0.0,
        r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": "hot_jupiters",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "shortest_period_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                "planets with orbital period under "
                "10 days and radius at least 8 Earth "
                "radii as published; nulls stay "
                "null; rows are sorted by orbital "
                "period here because TAP top-N "
                "ordering is not trusted, and "
                "light-year distance and "
                "shortest-period planet are derived "
                "here and labelled derived; the "
                "period/radius cuts are a named "
                "selection, not a physical class "
                "boundary, and a hot-jupiter page "
                "is not a planet census",
        "provenance": _prov(
            "hot_jupiters", now, evidence)}


def _binary_star_hosts(limit, fetch, now, evidence):
    columns = "hostname,sy_snum,sy_pnum,sy_dist"
    adql = (f"select {columns} from stellarhosts "
            "where sy_snum >= 2")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "binary star hosts rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("hostname"), str) \
                or not raw.get("hostname"):
            skipped_malformed += 1
            continue
        snum = raw.get("sy_snum")
        pnum = raw.get("sy_pnum")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "hostname": raw["hostname"],
            "star_count": snum
                if isinstance(snum, int)
                and not isinstance(snum, bool) else None,
            "planet_count": pnum
                if isinstance(pnum, int)
                and not isinstance(pnum, bool) else None,
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "provenance": _prov(
                "binary_star_hosts", now, evidence)})
    if not rows:
        raise ValueError(
            "binary star hosts rung returned no rows")
    rows.sort(key=lambda r: (
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["hostname"]))
    page = rows[:limit]
    counts = [r["star_count"] for r in rows
              if r["star_count"] is not None]
    return {
        "ok": True, "action": "binary_star_hosts",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "max_star_count_derived":
            max(counts) if counts else None,
        "nearest_derived": rows[0]["hostname"],
        "rows": page,
        "note": "NASA Exoplanet Archive stellarhosts "
                "hosts in systems with at least 2 "
                "stars as published; nulls stay "
                "null; rows are sorted by distance "
                "here because TAP top-N ordering "
                "is not trusted, and maximum star "
                "count, nearest host and light-year "
                "distance are derived here and "
                "labelled derived; a star count is "
                "a catalog tally, not proof the "
                "companion is bound, and a "
                "binary-host page is not a system "
                "census",
        "provenance": _prov(
            "binary_star_hosts", now, evidence)}


def _small_body_kind(query, limit, fetch, now, evidence):
    kind = (query or "c").strip().lower()
    if kind not in _SMALL_BODY_KINDS:
        return _bad(
            "small_body_kind query must be one of "
            f"{sorted(_SMALL_BODY_KINDS)}, got "
            f"{query!r}")
    qs = urllib.parse.urlencode({
        "fields": "full_name,pdes,class,diameter",
        "sb-kind": kind, "limit": limit})
    data = fetch(
        "https://ssd-api.jpl.nasa.gov/"
        f"sbdb_query.api?{qs}")
    if not isinstance(data, dict) \
            or not isinstance(data.get("data"), list) \
            or not data["data"]:
        raise ValueError(
            "small body kind rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data["data"]:
        if not isinstance(raw, (list, tuple)) \
                or len(raw) < 4:
            skipped_malformed += 1
            continue
        def _s(value):
            return value.strip() \
                if isinstance(value, str) \
                and value.strip() else None
        rows.append({
            "full_name": _s(raw[0]),
            "primary_designation": _s(raw[1]),
            "orbit_class": _s(raw[2]),
            "diameter_km": _to_float(raw[3]),
            "provenance": _prov(
                "small_body_kind", now, evidence)})
    if not rows:
        raise ValueError(
            "small body kind rung returned no rows")
    total = data.get("count")
    class_counts = {}
    for r in rows:
        if r["orbit_class"]:
            class_counts[r["orbit_class"]] = \
                class_counts.get(r["orbit_class"], 0) + 1
    return {
        "ok": True, "action": "small_body_kind",
        "kind": kind,
        "count": len(rows),
        "matched_rows": total
            if isinstance(total, int)
            and not isinstance(total, bool) else None,
        "page_cap": limit,
        "more_named": isinstance(total, int)
            and not isinstance(total, bool)
            and total > len(rows),
        "skipped_malformed_rows": skipped_malformed,
        "latest": rows[-1] if rows else None,
        "class_counts_derived": class_counts,
        "rows": rows,
        "note": "NASA/JPL SBDB small-body kind "
                "query page as published (closed "
                "a/c allowlist; other kinds are "
                "not claimed); empty fields stay "
                "null; class counts on the page "
                "are derived here and labelled "
                "derived, and the published total "
                "count is not the page size; a "
                "kind catalog page is not a "
                "close-approach forecast and kind "
                "membership is not an impact "
                "prediction",
        "provenance": _prov(
            "small_body_kind", now, evidence)}


def _eccentric_planets(limit, fetch, now, evidence):
    columns = ("pl_name,hostname,pl_orbper,"
               "pl_orbeccen,pl_rade,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            "where pl_orbeccen >= 0.6")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "eccentric planets rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "eccentricity":
                _to_float(raw.get("pl_orbeccen")),
            "radius_earth": _to_float(raw.get("pl_rade")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(
                "eccentric_planets", now, evidence)})
    if not rows:
        raise ValueError(
            "eccentric planets rung returned no rows")
    rows.sort(key=lambda r: (
        r["eccentricity"] is None,
        -(r["eccentricity"] or 0.0),
        r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": "eccentric_planets",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "most_eccentric_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                "planets with orbital eccentricity "
                "at least 0.6 as published; nulls "
                "stay null; rows are sorted by "
                "eccentricity here because TAP "
                "top-N ordering is not trusted, "
                "and light-year distance and "
                "most-eccentric planet are derived "
                "here and labelled derived; the "
                "0.6 cut is a named selection, not "
                "a physical class boundary, "
                "eccentricity is not an impact or "
                "stability prediction, and an "
                "eccentric page is not a planet "
                "census",
        "provenance": _prov(
            "eccentric_planets", now, evidence)}


def _super_earth_planets(limit, fetch, now, evidence):
    columns = ("pl_name,hostname,pl_orbper,pl_rade,"
               "pl_bmasse,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            "where pl_rade between 1.25 and 2 "
            "and pl_orbper < 100")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "super earth planets rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "radius_earth": _to_float(raw.get("pl_rade")),
            "mass_earth": _to_float(raw.get("pl_bmasse")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(
                "super_earth_planets", now, evidence)})
    if not rows:
        raise ValueError(
            "super earth planets rung returned no rows")
    rows.sort(key=lambda r: (
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": "super_earth_planets",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "nearest_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                "planets with radius 1.25 to 2 "
                "Earth radii and orbital period "
                "under 100 days as published; "
                "nulls stay null; rows are sorted "
                "by distance here because TAP "
                "top-N ordering is not trusted, "
                "and light-year distance and "
                "nearest planet are derived here "
                "and labelled derived; the "
                "radius/period cuts are a named "
                "selection, not a physical class "
                "boundary, radius is not "
                "habitability, and a super-earth "
                "page is not a planet census; the "
                "unbounded pscomppars selection "
                "is oversize against the sealed "
                "1MB rung cap, named not claimed, "
                "cap not raised",
        "provenance": _prov(
            "super_earth_planets", now, evidence)}


def _imaged_planets(limit, fetch, now, evidence):
    columns = ("pl_name,hostname,discoverymethod,"
               "pl_orbper,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            "where discoverymethod = 'Imaging'")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "imaged planets rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "discovery_method": raw.get("discoverymethod")
                if isinstance(
                    raw.get("discoverymethod"), str)
                and raw.get("discoverymethod") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(
                "imaged_planets", now, evidence)})
    if not rows:
        raise ValueError(
            "imaged planets rung returned no rows")
    rows.sort(key=lambda r: (
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": "imaged_planets",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "nearest_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                "planets with discovery method "
                "Imaging as published; nulls stay "
                "null; rows are sorted by distance "
                "here because TAP top-N ordering "
                "is not trusted, and light-year "
                "distance and nearest planet are "
                "derived here and labelled "
                "derived; discovery method is a "
                "catalog label, not proof of a "
                "direct image in hand, and an "
                "imaged page is not a planet "
                "census; the unbounded pscomppars "
                "selection is oversize against "
                "the sealed 1MB rung cap, named "
                "not claimed, cap not raised",
        "provenance": _prov(
            "imaged_planets", now, evidence)}



def _microlensing_planets(limit, fetch, now, evidence):
    columns = ("pl_name,hostname,discoverymethod,"
               "pl_orbper,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            "where discoverymethod = 'Microlensing'")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "microlensing planets rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "discovery_method": raw.get("discoverymethod")
                if isinstance(
                    raw.get("discoverymethod"), str)
                and raw.get("discoverymethod") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(
                "microlensing_planets", now, evidence)})
    if not rows:
        raise ValueError(
            "microlensing planets rung returned no rows")
    rows.sort(key=lambda r: (
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": "microlensing_planets",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "nearest_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                "planets with discovery method "
                "Microlensing as published; nulls stay "
                "null; rows are sorted by distance "
                "here because TAP top-N ordering "
                "is not trusted, and light-year "
                "distance and nearest planet are "
                "derived here and labelled "
                "derived; discovery method is a "
                "catalog label, not proof of a "
                "direct image in hand, and an "
                "imaged page is not a planet "
                "census; the unbounded pscomppars "
                "selection is oversize against "
                "the sealed 1MB rung cap, named "
                "not claimed, cap not raised",
        "provenance": _prov(
            "microlensing_planets", now, evidence)}



def _pulsar_timing_planets(limit, fetch, now, evidence):
    columns = ("pl_name,hostname,discoverymethod,"
               "pl_orbper,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            "where discoverymethod = 'Pulsar Timing'")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "pulsar timing planets rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "discovery_method": raw.get("discoverymethod")
                if isinstance(
                    raw.get("discoverymethod"), str)
                and raw.get("discoverymethod") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(
                "pulsar_timing_planets", now, evidence)})
    if not rows:
        raise ValueError(
            "pulsar timing planets rung returned no rows")
    rows.sort(key=lambda r: (
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": "pulsar_timing_planets",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "nearest_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                "planets with discovery method "
                "Pulsar Timing as published; nulls stay "
                "null; rows are sorted by distance "
                "here because TAP top-N ordering "
                "is not trusted, and light-year "
                "distance and nearest planet are "
                "derived here and labelled "
                "derived; discovery method is a "
                "catalog label, not proof of a "
                "direct image in hand, and an "
                "imaged page is not a planet "
                "census; the unbounded pscomppars "
                "selection is oversize against "
                "the sealed 1MB rung cap, named "
                "not claimed, cap not raised",
        "provenance": _prov(
            "pulsar_timing_planets", now, evidence)}



def _astrometry_planets(limit, fetch, now, evidence):
    columns = ("pl_name,hostname,discoverymethod,"
               "pl_orbper,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            "where discoverymethod = 'Astrometry'")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            "astrometry planets rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "discovery_method": raw.get("discoverymethod")
                if isinstance(
                    raw.get("discoverymethod"), str)
                and raw.get("discoverymethod") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(
                "astrometry_planets", now, evidence)})
    if not rows:
        raise ValueError(
            "astrometry planets rung returned no rows")
    rows.sort(key=lambda r: (
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": "astrometry_planets",
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "nearest_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                "planets with discovery method "
                "Astrometry as published; nulls stay "
                "null; rows are sorted by distance "
                "here because TAP top-N ordering "
                "is not trusted, and light-year "
                "distance and nearest planet are "
                "derived here and labelled "
                "derived; discovery method is a "
                "catalog label, not proof of a "
                "direct image in hand, and an "
                "imaged page is not a planet "
                "census; the unbounded pscomppars "
                "selection is oversize against "
                "the sealed 1MB rung cap, named "
                "not claimed, cap not raised",
        "provenance": _prov(
            "astrometry_planets", now, evidence)}


def _discovery_method_planets(action, method, label,
                              limit, fetch, now, evidence):
    columns = ("pl_name,hostname,discoverymethod,"
               "pl_orbper,sy_dist,disc_year")
    adql = (f"select {columns} from pscomppars "
            f"where discoverymethod = '{method}'")
    qs = urllib.parse.urlencode(
        {"query": adql, "format": "json"})
    data = fetch(
        "https://exoplanetarchive.ipac.caltech.edu/"
        f"TAP/sync?{qs}")
    if not isinstance(data, list) or not data:
        raise ValueError(
            f"{label} planets rung returned no rows")
    rows = []
    skipped_malformed = 0
    for raw in data:
        if not isinstance(raw, dict) or not isinstance(
                raw.get("pl_name"), str) \
                or not raw.get("pl_name"):
            skipped_malformed += 1
            continue
        year = raw.get("disc_year")
        dist_pc = _to_float(raw.get("sy_dist"))
        rows.append({
            "planet_name": raw["pl_name"],
            "hostname": raw.get("hostname")
                if isinstance(raw.get("hostname"), str)
                and raw.get("hostname") else None,
            "discovery_method": raw.get("discoverymethod")
                if isinstance(
                    raw.get("discoverymethod"), str)
                and raw.get("discoverymethod") else None,
            "orbital_period_days":
                _to_float(raw.get("pl_orbper")),
            "distance_pc": dist_pc,
            "distance_ly_derived": (
                round(dist_pc * PC_LY, 2)
                if dist_pc is not None else None),
            "discovery_year": year
                if isinstance(year, int)
                and not isinstance(year, bool) else None,
            "provenance": _prov(action, now, evidence)})
    if not rows:
        raise ValueError(
            f"{label} planets rung returned no rows")
    rows.sort(key=lambda r: (
        r["distance_pc"] is None,
        r["distance_pc"] or 0.0, r["planet_name"]))
    page = rows[:limit]
    return {
        "ok": True, "action": action,
        "count": len(page), "matched_rows": len(rows),
        "page_cap": limit,
        "more_named": len(rows) > len(page),
        "skipped_malformed_rows": skipped_malformed,
        "latest": page[-1] if page else None,
        "nearest_derived": rows[0]["planet_name"],
        "rows": page,
        "note": "NASA Exoplanet Archive pscomppars "
                f"planets with discovery method "
                f"{method} as published; nulls stay "
                "null; rows are sorted by distance "
                "here because TAP top-N ordering "
                "is not trusted, and light-year "
                "distance and nearest planet are "
                "derived here and labelled "
                "derived; discovery method is a "
                "catalog label, not proof of "
                "habitability or a surface, and a "
                f"{label} page is not a planet "
                "census; the unbounded pscomppars "
                "selection is bounded by the sealed "
                "1MB rung cap, cap not raised, "
                "oversize would fail named at the "
                "rung, named not claimed",
        "provenance": _prov(action, now, evidence)}


def _transit_timing_planets(limit, fetch, now, evidence):
    return _discovery_method_planets(
        "transit_timing_planets",
        "Transit Timing Variations", "transit timing",
        limit, fetch, now, evidence)


def _eclipse_timing_planets(limit, fetch, now, evidence):
    return _discovery_method_planets(
        "eclipse_timing_planets",
        "Eclipse Timing Variations", "eclipse timing",
        limit, fetch, now, evidence)


def _orbital_brightness_planets(limit, fetch, now, evidence):
    return _discovery_method_planets(
        "orbital_brightness_planets",
        "Orbital Brightness Modulation",
        "orbital brightness", limit, fetch, now, evidence)


def parse_ask(text: str) -> dict[str, Any]:
    t = " ".join((text or "").strip().split())
    if not t:
        return _bad("ask text must not be empty")
    low = t.lower()
    if low in ("space status", "space observatory status"):
        return {"action": "status"}
    if low in ("space sources", "list space sources"):
        return {"action": "sources"}
    coord = re.search(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", t)
    point: dict[str, Any] = {}
    if coord:
        point = {"latitude": float(coord.group(1)),
                 "longitude": float(coord.group(2))}
    if re.search(r"\b(sky brief|space brief)\b", low):
        return {"action": "sky_brief", **point}
    if re.search(r"\b(people in space|who is in space|"
                 r"astronauts in space|humans in space|"
                 r"crew in space)\b", low):
        return {"action": "people_in_space"}
    if re.search(r"\b(space stations|stations in orbit|"
                 r"list stations)\b", low):
        return {"action": "stations"}
    if re.search(r"\bconjunctions?\b", low):
        out = {"action": "conjunctions", "days": 90, **point}
        for planet in PLANET_NAMES:
            if re.search(r"\b" + planet.lower() + r"\b", low):
                out["query"] = planet.lower()
                break
        else:
            if re.search(r"\bmoon\b", low):
                out["query"] = "moon"
            elif re.search(r"\bsun\b", low):
                out["query"] = "sun"
            elif re.search(r"\bplanets?\b", low):
                out["query"] = "planet"
        if "closest" in low:
            out["sort"] = "dist"
        m = re.search(r"(?:next|for)\s+(\d+)\s+days?", low)
        if m:
            out["days"] = int(m.group(1))
        return out
    if re.search(r"\b(observing plan|observing tonight|"
                 r"what can i see tonight|"
                 r"what is visible tonight|"
                 r"best targets tonight|"
                 r"targets tonight)\b", low):
        out = {"action": "observing_plan", **point}
        for kind in ("deep sky", "constellations", "planets",
                     "stars", "moon"):
            if kind in low:
                out["query"] = {
                    "deep sky": "deep_sky",
                    "constellations": "constellation",
                    "planets": "planet", "stars": "star",
                    "moon": "moon"}[kind]
                break
        return out
    m = re.search(
        r"\bclose approaches? (?:for|of)\s+(.+?)"
        r"(?:\s+next\s+(\d+)\s+days?)?$", low)
    if m:
        out = {"action": "close_approach_detail",
               "query": m.group(1).strip(),
               "days": 366, "max_dist_au": 0.5}
        if m.group(2):
            out["days"] = int(m.group(2))
        return out
    m = re.search(r"\bclose approach detail\s+(.+)$", low)
    if m:
        return {"action": "close_approach_detail",
                "query": m.group(1).strip(), "days": 366,
                "max_dist_au": 0.5}
    m = re.search(
        r"\b(satellite catalog entry|satcat entry|"
        r"satcat)\s+(\d+)\b", low)
    if m:
        return {"action": "satellite_catalog_entry",
                "norad_id": int(m.group(2))}
    if re.search(r"\b(solar edited events|edited solar "
                 r"events|edited events)\b", low):
        out = {"action": "solar_edited_events",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(small body query|sbdb query|"
                 r"small bodies query)\b", low):
        out = {"action": "small_body_query",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(xray flux 1 day|x-ray flux 1 day|"
                 r"goes xray 1 day)\b", low):
        out = {"action": "xray_flux_1day", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(nearest planets|closest planets|"
                 r"nearest exoplanets)\b", low):
        out = {"action": "nearest_planets", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    m = re.search(
        r"\b(small body class|sbdb class)"
        r"(?:\s+([a-z]{2,4}))?\b", low)
    if m:
        out = {"action": "small_body_class",
               "query": (m.group(2) or "apo").upper(),
               "limit": 10}
        mm = re.search(r"(\d+)\s+rows?", low)
        if mm:
            out["limit"] = int(mm.group(1))
        return out
    if re.search(r"\b(temperate planets|"
                 r"temperate exoplanets)\b", low):
        out = {"action": "temperate_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(multiplanet systems|"
                 r"multi-planet systems|"
                 r"many planet systems)\b", low):
        out = {"action": "multiplanet_systems",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    m = re.search(
        r"\b(small body group|sbdb group)"
        r"(?:\s+(neo|pha))?\b", low)
    if m:
        out = {"action": "small_body_group",
               "query": (m.group(2) or "pha").lower(),
               "limit": 10}
        mm = re.search(r"(\d+)\s+rows?", low)
        if mm:
            out["limit"] = int(mm.group(1))
        return out
    if re.search(r"\b(hot jupiters|"
                 r"hot jupiter planets)\b", low):
        out = {"action": "hot_jupiters",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(binary star hosts|"
                 r"binary hosts|"
                 r"multiple star hosts)\b", low):
        out = {"action": "binary_star_hosts",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    m = re.search(
        r"\b(small body kind|sbdb kind)"
        r"(?:\s+(a|c))?\b", low)
    if m:
        out = {"action": "small_body_kind",
               "query": (m.group(2) or "c").lower(),
               "limit": 10}
        mm = re.search(r"(\d+)\s+rows?", low)
        if mm:
            out["limit"] = int(mm.group(1))
        return out
    if re.search(r"\b(eccentric planets|"
                 r"high eccentricity planets)\b", low):
        out = {"action": "eccentric_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(super earth planets|"
                 r"super-earth planets|"
                 r"super earths)\b", low):
        out = {"action": "super_earth_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(imaged planets|"
                 r"directly imaged planets|"
                 r"imaging planets)\b", low):
        out = {"action": "imaged_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(microlensing planets|"
                 r"microlensing exoplanets)\b", low):
        out = {"action": "microlensing_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(pulsar timing planets|"
                 r"pulsar planets)\b", low):
        out = {"action": "pulsar_timing_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(astrometry planets|"
                 r"astrometric planets)\b", low):
        out = {"action": "astrometry_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(transit timing planets|"
                 r"transit timing variation planets|"
                 r"ttv planets)\b", low):
        out = {"action": "transit_timing_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(eclipse timing planets|"
                 r"eclipse timing variation planets|"
                 r"etv planets)\b", low):
        out = {"action": "eclipse_timing_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(orbital brightness planets|"
                 r"orbital brightness modulation planets|"
                 r"brightness modulation planets)\b", low):
        out = {"action": "orbital_brightness_planets",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    m = re.search(
        r"\b(satellite positions|positions of satellite|"
        r"satellite position history)\s+(\d+)\b", low)
    if m:
        return {"action": "satellite_positions",
                "norad_id": int(m.group(2))}
    m = re.search(
        r"\b(satellite catalog group|satcat group)"
        r"(?:\s+([a-z0-9_-]+))?\b", low)
    if m:
        out = {"action": "satellite_catalog_group",
               "query": m.group(2) or "stations",
               "limit": 10}
        mm = re.search(r"(\d+)\s+rows?", low)
        if mm:
            out["limit"] = int(mm.group(1))
        return out
    if re.search(r"\b(stellar hosts|nearest host stars|"
                 r"exoplanet host stars)\b", low):
        out = {"action": "stellar_hosts", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(rtsw ephemerides|real time solar "
                 r"wind ephemerides|solar wind "
                 r"ephemerides)\b", low):
        out = {"action": "rtsw_ephemerides",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(tracked satellites|satellites "
                 r"tracked|wheretheiss satellites)\b",
                 low):
        out = {"action": "tracked_satellites",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(coordinates lookup|timezone for "
                 r"coordinates|country for coordinates)\b",
                 low):
        return {"action": "coordinates_lookup", **point}
    if re.search(r"\b(secondary differential electron "
                 r"flux 6 hour|secondary differential "
                 r"electrons 6 hour)\b", low):
        out = {"action":
               "differential_electron_flux_secondary_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary differential proton "
                 r"flux 6 hour|secondary differential "
                 r"protons 6 hour)\b", low):
        out = {"action":
               "differential_proton_flux_secondary_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary xray flux 6 hour|"
                 r"secondary xrays 6 hour)\b", low):
        out = {"action": "xray_flux_secondary_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary electron flux 6 hour|"
                 r"secondary integral electrons 6 hour)\b",
                 low):
        out = {"action":
               "electron_flux_secondary_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary proton flux 6 hour|"
                 r"secondary integral protons 6 hour)\b",
                 low):
        out = {"action":
               "proton_flux_secondary_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary magnetometer 6 hour|"
                 r"secondary magnetometers 6 hour)\b",
                 low):
        out = {"action":
               "magnetometer_secondary_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(differential electron flux 6 hour|"
                 r"differential electrons 6 hour)\b", low):
        out = {"action":
               "differential_electron_flux_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(differential proton flux 6 hour|"
                 r"differential protons 6 hour)\b", low):
        out = {"action":
               "differential_proton_flux_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(electron flux 6 hour|electron flux "
                 r"6-hour|integral electrons 6 hour)\b",
                 low):
        out = {"action": "electron_flux_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(xray flux 6 hour|xray flux "
                 r"6-hour|xrays 6 hour)\b", low):
        out = {"action": "xray_flux_6hour", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(proton flux 6 hour|proton flux "
                 r"6-hour|integral protons 6 hour)\b",
                 low):
        out = {"action": "proton_flux_6hour", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(magnetometer 6 hour|"
                 r"magnetometers 6 hour|magnetometer "
                 r"6-hour)\b", low):
        out = {"action": "magnetometer_6hour",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(sentry impacts|sentry impact "
                 r"monitoring)\b", low):
        out = {"action": "sentry_impacts", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(scout neocp|neocp scout|"
                 r"scout candidates)\b", low):
        out = {"action": "scout_neocp", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(sunspot report|sunspot reports)\b",
                 low):
        out = {"action": "sunspot_report", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary electron flux 3 day|"
                 r"electron flux secondary 3 day)\b", low):
        out = {"action": "electron_flux_secondary_3day",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary differential "
                 r"electron flux 3 day|"
                 r"differential electron flux "
                 r"secondary 3 day)\b", low):
        out = {"action":
               "differential_electron_flux_secondary_3day",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary xray flares 7 day|"
                 r"xray flares 7 day secondary|"
                 r"secondary xray flares 7day)\b", low):
        out = {"action": "xray_flares_7day_secondary",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary magnetometer 3 day|"
                 r"magnetometer secondary 3 day|"
                 r"goes secondary magnetometer 3 day)\b", low):
        out = {"action": "magnetometer_secondary_3day",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary proton flux 3 day|"
                 r"proton flux secondary 3 day)\b", low):
        out = {"action":
               "proton_flux_secondary_3day",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary differential "
                 r"electron flux|"
                 r"differential electron flux "
                 r"secondary)\b", low):
        out = {"action":
               "differential_electron_flux_secondary",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(differential electron flux 3 day|"
                 r"differential electrons 3 day)\b", low):
        out = {"action": "differential_electron_flux_3day",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(magnetometer 3 day|"
                 r"goes magnetometer 3 day|"
                 r"magnetometer 3day)\b", low):
        out = {"action": "magnetometer_3day",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary differential proton flux|"
                 r"differential proton flux secondary)\b", low):
        out = {"action":
               "differential_proton_flux_secondary",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(proton flux 3 day|"
                 r"protons last 3 days|"
                 r"integral protons 3 day)\b", low):
        out = {"action": "proton_flux_3day", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(boulder k index minute|"
                 r"boulder k index|boulder k)\b", low):
        out = {"action": "boulder_k_minute", "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary proton flux|"
                 r"goes secondary protons|"
                 r"proton flux secondary)\b", low):
        out = {"action": "proton_flux_secondary",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary magnetometer|"
                 r"goes secondary magnetometer|"
                 r"magnetometer secondary)\b", low):
        out = {"action": "magnetometer_secondary",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary xray flux|"
                 r"goes secondary xrays|"
                 r"xray flux secondary)\b", low):
        out = {"action": "xray_flux_secondary",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary electron flux|"
                 r"goes secondary electrons|"
                 r"electron flux secondary)\b", low):
        out = {"action": "electron_flux_secondary",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(secondary xray flare latest|"
                 r"latest secondary xray flare|"
                 r"goes secondary flare)\b", low):
        return {"action": "xray_flare_latest_secondary",
                "limit": 5}
    if re.search(r"\b(electron flux 3 day|"
                 r"electrons last 3 days|"
                 r"integral electrons 3 day)\b", low):
        out = {"action": "electron_flux_3day",
               "limit": 10}
        m = re.search(r"(\d+)\s+rows?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(10 ?cm flux|10cm solar flux)\b",
                 low):
        return {"action": "solar_flux_10cm", "limit": 5}
    if re.search(r"\b(aurora ovation|ovation aurora|"
                 r"ovation forecast)\b", low):
        out = {"action": "aurora_ovation", "limit": 10}
        m = re.search(r"(\d+)\s+cells?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(xray flares 7 day|x-ray flares "
                 r"7 day|flares last 7 days|"
                 r"flare catalog 7 day)\b", low):
        out = {"action": "xray_flares_7day", "limit": 10}
        m = re.search(r"(\d+)\s+flares?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(solar probabilities|flare "
                 r"probabilities|solar probability)\b",
                 low):
        out = {"action": "solar_probabilities",
               "limit": 7}
        m = re.search(r"(\d+)\s+days?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(latest xray flare|latest x-ray "
                 r"flare|xray flare latest|"
                 r"x-ray flare latest)\b", low):
        return {"action": "xray_flare_latest"}
    if re.search(r"\b(solar cycle predicted|predicted "
                 r"solar cycle|sunspot prediction|"
                 r"predicted sunspots?)\b", low):
        out = {"action": "solar_cycle_predicted",
               "limit": 12}
        m = re.search(r"(\d+)\s+months?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(solar cycle observed|observed "
                 r"solar cycle|solar cycle indices|"
                 r"observed sunspots?)\b", low):
        out = {"action": "solar_cycle_observed",
               "limit": 12}
        m = re.search(r"(\d+)\s+months?", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(solar flares?|flare activity|"
                 r"x-ray flux|goes xray)\b", low):
        out = {"action": "flare_activity", "hours": 24}
        h = re.search(r"(?:last|past)\s+(\d+)\s+hours?",
                      low)
        if h:
            out["hours"] = int(h.group(1))
        return out
    m = re.search(
        r"\b(?:satellite search|find satellite|"
        r"search satellites?(?: for)?)\s+(.+)$", low)
    if m:
        return {"action": "satellite_search",
                "query": m.group(1).strip()}
    if re.search(r"\b(differential proton|"
                 r"differential protons)\b", low):
        out = {"action": "differential_proton_flux",
               "hours": 24, "query": "all"}
        h = re.search(r"(?:last|past)\s+(\d+)\s+hours?",
                      low)
        if h:
            out["hours"] = int(h.group(1))
        c = re.search(r"\bchannel\s+(p\d+[abc]?)\b", low)
        if c:
            out["query"] = c.group(1).upper()
        return out
    if re.search(r"\b(differential electron|"
                 r"differential electrons)\b", low):
        out = {"action": "differential_electron_flux",
               "hours": 24, "query": "all"}
        h = re.search(r"(?:last|past)\s+(\d+)\s+hours?",
                      low)
        if h:
            out["hours"] = int(h.group(1))
        e = re.search(r"\b(\d+)\s*kev\b", low)
        if e:
            out["query"] = e.group(1)
        return out
    if re.search(r"\b(planetary k index minute|"
                 r"planetary k minute|kp minute|"
                 r"1-minute kp|one minute kp)\b", low):
        out = {"action": "planetary_k_minute", "hours": 6}
        h = re.search(r"(?:last|past)\s+(\d+)\s+hours?",
                      low)
        if h:
            out["hours"] = int(h.group(1))
        return out
    if re.search(r"\b(proton flux|solar protons?|"
                 r"radiation storm|s-scale)\b", low):
        out = {"action": "proton_flux", "hours": 24}
        h = re.search(r"(?:last|past)\s+(\d+)\s+hours?",
                      low)
        if h:
            out["hours"] = int(h.group(1))
        e = re.search(r">=\s*(\d+)\s*mev", low)
        if e:
            out["query"] = f">={e.group(1)} MeV"
        return out
    if re.search(r"\b(solar regions?|active regions?|"
                 r"sunspots?)\b", low):
        out = {"action": "solar_regions", "sort": "area"}
        m2 = re.search(r"\bregion\s+(\d{3,5})\b", low)
        if m2:
            out["query"] = m2.group(1)
        return out
    m = re.search(
        r"\b(?:satellite group|satellites in group|"
        r"group of satellites)\s+([a-z0-9 _-]+)$", low)
    if m:
        return {"action": "satellite_group",
                "query": m.group(1).strip()}
    if re.search(r"\b(electron flux|solar electrons?|"
                 r"charging flux)\b", low):
        out = {"action": "electron_flux", "hours": 24}
        h = re.search(r"(?:last|past)\s+(\d+)\s+hours?",
                      low)
        if h:
            out["hours"] = int(h.group(1))
        return out
    if re.search(r"\b(dst index|geomagnetic dst|"
                 r"kyoto dst)\b", low):
        out = {"action": "geomagnetic_dst", "days": 7}
        d = re.search(r"(?:last|past)\s+(\d+)\s+days?",
                      low)
        if d:
            out["days"] = int(d.group(1))
        return out
    if re.search(r"\b(fireballs?|bolides?)\b", low):
        out = {"action": "fireballs", "days": 365,
               "sort": "date"}
        d = re.search(r"(?:last|past)\s+(\d+)\s+days?",
                      low)
        if d:
            out["days"] = int(d.group(1))
        if "biggest" in low or "largest" in low:
            out["sort"] = "energy"
        return out
    if re.search(r"\b(goes magnetometer|magnetometer|"
                 r"geostationary magnetic field)\b", low):
        out = {"action": "goes_magnetometer", "hours": 24}
        h = re.search(r"(?:last|past)\s+(\d+)\s+hours?",
                      low)
        if h:
            out["hours"] = int(h.group(1))
        return out
    if re.search(r"\b(solar radio flux|f10\.7|"
                 r"10\.7 ?cm flux|radio flux)\b", low):
        out = {"action": "solar_radio_flux", "days": 30,
               "query": "all"}
        d = re.search(r"(?:last|past)\s+(\d+)\s+days?",
                      low)
        if d:
            out["days"] = int(d.group(1))
        for schedule in ("morning", "noon", "afternoon"):
            if schedule in low:
                out["query"] = schedule
        return out
    if re.search(r"\b(noaa scales?|space weather scales?|"
                 r"r/s/g scales?)\b", low):
        out = {"action": "noaa_scales", "query": "all"}
        if "forecast" in low:
            out["query"] = "forecast"
        elif "yesterday" in low:
            out["query"] = "yesterday"
        elif "current" in low or "today" in low:
            out["query"] = "current"
        return out
    m = re.search(r"\b(?:asteroid detail|asteroid|"
                  r"small body)\s+(.+)$", low)
    if m and "near earth" not in low \
            and "close approach" not in low:
        return {"action": "asteroid_detail",
                "query": m.group(1).strip()}
    if re.search(r"\b(solar wind|imf bz|bz component)\b",
                 low):
        out = {"action": "solar_wind_detail", "hours": 1}
        h = re.search(r"(?:last|past)\s+(\d+)\s+hours?",
                      low)
        if h:
            out["hours"] = int(h.group(1))
        return out
    if re.search(r"\b(station passes|passes overhead|"
                 r"what passes overhead)\b", low):
        out = {"action": "station_passes", "hours": 24,
               **point}
        h = re.search(r"(?:next|for)\s+(\d+)\s+hours?",
                      low)
        if h:
            out["hours"] = int(h.group(1))
        return out
    if re.search(r"\bcomets?\b", low):
        out = {"action": "comets", "days": 180,
               "max_dist_au": 0.5, **point}
        m = re.search(r"(?:next|for)\s+(\d+)\s+days?", low)
        if m:
            out["days"] = int(m.group(1))
        if "closest" in low:
            out["sort"] = "dist"
        return out
    if re.search(r"\b(aurora|northern lights|"
                 r"southern lights)\b", low):
        out = {"action": "aurora", "hours": 48, **point}
        m = re.search(r"(?:next|for)\s+(\d+)\s+hours?", low)
        if m:
            out["hours"] = int(m.group(1))
        return out
    if re.search(r"\b(space weather (alerts?|warnings?|"
                 r"watches)|swpc alerts?|geomagnetic "
                 r"(alerts?|warnings?))\b", low):
        out = {"action": "space_weather_alerts", "days": 7}
        if "geomagnetic" in low:
            out["query"] = "g"
        elif "warning" in low:
            out["query"] = "warning"
        elif "watch" in low:
            out["query"] = "watch"
        m = re.search(r"(?:next|for|last)\s+(\d+)\s+days?",
                      low)
        if m:
            out["days"] = int(m.group(1))
        return out
    if re.search(r"\blaunch windows?\b", low):
        out = {"action": "launch_windows"}
        m = re.search(r"launch windows?\s+for\s+(.+)$", low)
        if m:
            out["query"] = m.group(1).strip()
        return out
    m = re.search(r"launch detail\s+([0-9a-fA-F-]{36})\b", low)
    if m:
        return {"action": "launch_detail",
                "launch_id": m.group(1)}
    m = re.search(r"\bsatellite\s+(\d+)\b", low)
    if m:
        out = {"action": "satellite",
               "norad_id": int(m.group(1)), **point}
        h = re.search(r"(?:next|for)\s+(\d+)\s+hours?", low)
        if h:
            out["hours"] = int(h.group(1))
        return out
    for alias in sorted(SATELLITE_ALIASES, key=len, reverse=True):
        if alias == "iss":
            continue
        if re.search(r"\b" + re.escape(alias) + r"\b", low):
            out = {"action": "satellite", "query": alias, **point}
            h = re.search(r"(?:next|for)\s+(\d+)\s+hours?", low)
            if h:
                out["hours"] = int(h.group(1))
            return out
    if re.search(r"\beclipses?\b", low):
        out = {"action": "eclipses", "days": 730, **point}
        if "solar" in low:
            out["query"] = "solar"
        elif "lunar" in low:
            out["query"] = "lunar"
        m = re.search(r"(?:next|for)\s+(\d+)\s+days?", low)
        if m:
            out["days"] = int(m.group(1))
        return out
    if re.search(r"\b(solstice|equinox|perihelion|aphelion|"
                 r"seasons?)\b", low):
        out = {"action": "seasons", "days": 400}
        for kind in ("solstice", "equinox", "perihelion",
                     "aphelion"):
            if kind in low:
                out["query"] = kind
                break
        m = re.search(r"(?:next|for)\s+(\d+)\s+days?", low)
        if m:
            out["days"] = int(m.group(1))
        return out
    if re.search(r"\b(sunrise|sunset|twilight|day length|"
                 r"where is the sun|sun position|"
                 r"solar noon)\b", low):
        return {"action": "sun", **point}
    m = re.search(r"\b(?:messier|m)\s?(\d{1,3})\b", low)
    if m and ("messier" in low or "deep" in low
              or re.search(r"\bm\d{1,3}\b", low)):
        return {"action": "deep_sky",
                "query": "m" + m.group(1), **point}
    for dso in sorted(DEEP_SKY_NAMES, key=len, reverse=True):
        if re.search(r"\b" + re.escape(dso.lower()) + r"\b",
                     low):
            return {"action": "deep_sky",
                    "query": dso.lower(), **point}
    if re.search(r"\b(deep sky|deep-sky|messier|galaxies|"
                 r"nebulae|star clusters?)\b", low):
        out = {"action": "deep_sky", **point}
        if "galax" in low:
            out["query"] = "galaxy"
        elif "nebula" in low:
            out["query"] = "nebula"
        elif "cluster" in low:
            out["query"] = "cluster"
        return out
    if re.search(r"\bconstellations?\b", low):
        out = {"action": "constellations", **point}
        for name in sorted(CONSTELLATION_NAMES, key=len,
                           reverse=True):
            if re.search(r"\b" + re.escape(name.lower())
                         + r"\b", low):
                out["query"] = name.lower()
                break
        return out
    for name in sorted(CONSTELLATION_NAMES, key=len,
                       reverse=True):
        if re.search(r"\bis " + re.escape(name.lower())
                     + r" (up|visible)\b", low):
            return {"action": "constellations",
                    "query": name.lower(), **point}
    for planet in PLANET_NAMES:
        if re.search(r"\b" + planet.lower() + r"\b", low):
            return {"action": "planets",
                    "query": planet.lower(), **point}
    if re.search(r"\b(visible planets|planets tonight|"
                 r"planet positions|where are the planets|"
                 r"planets in the sky)\b", low):
        return {"action": "planets", **point}
    m = re.search(r"stars? in ([a-z ]+?)(?: at | tonight|$)",
                  low)
    if m:
        return {"action": "stars",
                "query": m.group(1).strip(), **point}
    for star in BRIGHT_STAR_NAMES:
        if re.search(r"\b" + re.escape(star.lower())
                     + r"\b", low):
            return {"action": "stars",
                    "query": star.lower(), **point}
    if re.search(r"\b(bright stars|stars tonight|"
                 r"brightest stars|star chart)\b", low):
        return {"action": "stars", **point}
    if re.search(r"\b(moon|moon phase|lunar)\b", low):
        return {"action": "moon", **point}
    if re.search(r"\b(meteor|meteors|meteor shower|"
                 r"shooting stars?)\b", low):
        out = {"action": "meteors", "days": 90, **point}
        m = re.search(r"(?:next|for)\s+(\d+)\s+days?", low)
        if m:
            out["days"] = int(m.group(1))
        return out
    if re.search(r"\b(iss|space station)\b", low):
        out: dict[str, Any] = {"action": "iss", **point}
        m = re.search(r"(?:next|for)\s+(\d+)\s+hours?", low)
        if m:
            out["hours"] = int(m.group(1))
        return out
    if re.search(r"\b(launches|launch|rocket)\b", low):
        out = {"action": "launches"}
        m = re.search(r"(?:next|top)\s+(\d+)\b", low)
        if m:
            out["limit"] = int(m.group(1))
        return out
    if re.search(r"\b(asteroids?|neo|near[- ]earth|close approach)\b",
                 low):
        out = {"action": "neo"}
        m = re.search(r"(?:next|for)\s+(\d+)\s+days?", low)
        if m:
            out["days"] = int(m.group(1))
        if "closest" in low:
            out["sort"] = "dist"
        return out
    if re.search(r"\b(space weather|solar wind|solar|kp index|"
                 r"geomagnetic|aurora)\b", low):
        return {"action": "solar"}
    m = re.search(r"exoplanets?\s+(?:for|around|of)\s+(.+)$", low)
    if m:
        return {"action": "exoplanet",
                "query": m.group(1).strip()}
    if re.search(r"\b(exoplanets?|recent planets?)\b", low):
        return {"action": "exoplanet"}
    return _bad("could not parse ask; try 'where is the iss', "
                "'iss passes at 6.45, 3.39 next 24 hours', 'where "
                "is hubble', 'satellite 20580 passes at 6.45, "
                "3.39', 'moon phase', 'meteor showers next 60 "
                "days', 'next launches', 'launch detail <uuid>', "
                "'where is jupiter', 'planets tonight at 6.45, "
                "3.39', 'next eclipse', 'bright stars at 6.45, "
                "3.39', 'stars in orion', "
                "'constellations tonight at 6.45, 3.39', "
                "'deep sky tonight at 6.45, 3.39', 'messier "
                "31', 'sunrise at 6.45, 3.39', 'next "
                "solstice', 'who is in space', 'space "
                "stations', 'conjunctions next 90 days', "
                "'observing plan at 6.45, 3.39', "
                "'comets near earth next 180 days', "
                "'aurora tonight at 64.1, -21.9', "
                "'space weather alerts', "
                "'launch windows', "
                "'asteroids near earth next 14 "
                "days', 'space weather', 'exoplanets for "
                "TRAPPIST-1', 'sky brief at 6.45, 3.39', "
                "'close approaches for 99942 next 366 "
                "days', 'solar flares last 24 hours', "
                "'satellite search goes', "
                "'proton flux last 24 hours', "
                "'solar regions', "
                "'satellite group stations'")


# ----------------------------------------------------------------- main

def space_observatory(
    action: str = "status", query: str = "", text: str = "",
    latitude: Any = None, longitude: Any = None,
    days: Any = 14, limit: Any = 10, hours: Any = 24,
    min_elevation: Any = 10, max_dist_au: Any = 0.05,
    sort: str = "date", norad_id: Any = None,
    launch_id: str = "",
    *, _fetch: Callable[[str], Any] | None = None,
    _now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    if not isinstance(action, str) \
            or action.strip().lower() not in ACTIONS:
        return _bad(f"action must be one of {ACTIONS}, "
                    f"got {action!r}")
    action = action.strip().lower()
    if action == "ask":
        parsed = parse_ask(text or query)
        if parsed.get("ok") is False:
            return parsed
        action = parsed.pop("action")
        latitude = parsed.get("latitude", latitude)
        longitude = parsed.get("longitude", longitude)
        days = parsed.get("days", days)
        limit = parsed.get("limit", limit)
        hours = parsed.get("hours", hours)
        sort = parsed.get("sort", sort)
        query = parsed.get("query", query)
        max_dist_au = parsed.get("max_dist_au", max_dist_au)
        norad_id = parsed.get("norad_id", norad_id)
        launch_id = parsed.get("launch_id", launch_id)
    now = _now()
    fetch = _fetch or _fetch_json
    # Injected data is fixture evidence, always; only the default
    # network fetcher may claim "live".
    evidence = "live" if _fetch is None else "injected_fixture"
    if action == "status":
        return {"ok": True, "action": "status",
                "sources": _SOURCES, "actions": list(ACTIONS),
                "caps": {"limit": MAX_LIMIT,
                         "query_chars": MAX_QUERY,
                         "neo_days": f"1..{MAX_NEO_DAYS}",
                         "meteor_days": f"1..{MAX_METEOR_DAYS}",
                         "eclipse_days":
                             f"1..{MAX_ECLIPSE_DAYS}",
                         "planets": list(PLANET_NAMES),
                         "bright_stars_catalog": 40,
                         "constellations_catalog": "39 of 88",
                         "deep_sky_catalog": "36 of 110",
                         "season_days":
                             f"1..{MAX_SEASON_DAYS}",
                         "conjunction_days":
                             f"1..{MAX_CONJUNCTION_DAYS}",
                         "comet_days": f"1..{MAX_COMET_DAYS}",
                         "aurora_hours":
                             f"1..{MAX_AURORA_HOURS}",
                         "alert_days": f"1..{MAX_ALERT_DAYS}",
                         "launch_window_page_cap": MAX_LIMIT,
                         "solar_wind_hours":
                             f"1..{MAX_SOLAR_WIND_HOURS}",
                         "station_pass_hours":
                             f"1..{MAX_STATION_PASS_HOURS}",
                         "station_pass_objects":
                             [n for n, _i in
                              _STATION_PASS_OBJECTS],
                         "close_approach_days":
                             f"1..{MAX_CLOSE_APPROACH_DAYS}",
                         "flare_hours":
                             f"1..{MAX_FLARE_HOURS}",
                         "proton_hours":
                             f"1..{MAX_PROTON_HOURS}",
                         "proton_energies":
                             list(_PROTON_ENERGIES),
                         "satellite_groups":
                             sorted(_SATELLITE_GROUPS),
                         "electron_hours":
                             f"1..{MAX_ELECTRON_HOURS}",
                         "electron_bands":
                             list(_ELECTRON_BANDS),
                         "dst_days": f"1..{MAX_DST_DAYS}",
                         "fireball_days":
                             f"1..{MAX_FIREBALL_DAYS}",
                         "fireball_sorts": ["date",
                                            "energy"],
                         "magnetometer_hours":
                             f"1..{MAX_MAGNETOMETER_HOURS}",
                         "radio_flux_days":
                             f"1..{MAX_RADIO_FLUX_DAYS}",
                         "radio_flux_schedules":
                             list(_RADIO_SCHEDULES),
                         "noaa_scale_views":
                             list(_SCALE_VIEWS),
                         "differential_hours":
                             f"1..{MAX_DIFFERENTIAL_HOURS}",
                         "differential_proton_channels":
                             list(_PROTON_CHANNELS),
                         "differential_electron_energies_kev":
                             list(_ELECTRON_ENERGIES),
                         "k_minute_hours":
                             f"1..{MAX_K_MINUTE_HOURS}",
                         "solar_cycle_page_cap": MAX_LIMIT,
                         "ovation_page_cap": MAX_LIMIT,
                         "flares_7day_page_cap": MAX_LIMIT,
                         "solar_probabilities_page_cap":
                             MAX_LIMIT,
                         "secondary_flare_page_cap":
                             MAX_LIMIT,
                         "electron_flux_3day_page_cap":
                             MAX_LIMIT,
                         "solar_flux_10cm_page_cap":
                             MAX_LIMIT,
                         "proton_flux_3day_page_cap":
                             MAX_LIMIT,
                         "boulder_k_minute_page_cap":
                             MAX_LIMIT,
                         "electron_flux_secondary_page_cap":
                             MAX_LIMIT,
                         "proton_flux_secondary_page_cap":
                             MAX_LIMIT,
                         "magnetometer_secondary_page_cap":
                             MAX_LIMIT,
                         "xray_flux_secondary_page_cap":
                             MAX_LIMIT,
                         "differential_electron_flux_3day_page_cap":
                             MAX_LIMIT,
                         "magnetometer_3day_page_cap":
                             MAX_LIMIT,
                         "differential_proton_flux_secondary_page_cap":
                             MAX_LIMIT,
                         "magnetometer_secondary_3day_page_cap":
                             MAX_LIMIT,
                         "proton_flux_secondary_3day_page_cap":
                             MAX_LIMIT,
                         "differential_electron_flux_secondary_page_cap":
                             MAX_LIMIT,
                         "electron_flux_secondary_3day_page_cap":
                             MAX_LIMIT,
                         "differential_electron_flux_secondary_3day_page_cap":
                             MAX_LIMIT,
                         "xray_flares_7day_secondary_page_cap":
                             MAX_LIMIT,
                         "sentry_impacts_page_cap":
                             MAX_LIMIT,
                         "scout_neocp_page_cap":
                             MAX_LIMIT,
                         "sunspot_report_page_cap":
                             MAX_LIMIT,
                         "xray_flux_6hour_page_cap":
                             MAX_LIMIT,
                         "proton_flux_6hour_page_cap":
                             MAX_LIMIT,
                         "magnetometer_6hour_page_cap":
                             MAX_LIMIT,
                         "electron_flux_6hour_page_cap":
                             MAX_LIMIT,
                         "differential_electron_flux_6hour_page_cap":
                             MAX_LIMIT,
                         "differential_proton_flux_6hour_page_cap":
                             MAX_LIMIT,
                         "electron_flux_secondary_6hour_page_cap":
                             MAX_LIMIT,
                         "proton_flux_secondary_6hour_page_cap":
                             MAX_LIMIT,
                         "magnetometer_secondary_6hour_page_cap":
                             MAX_LIMIT,
                         "differential_electron_flux_secondary_6hour_page_cap":
                             MAX_LIMIT,
                         "differential_proton_flux_secondary_6hour_page_cap":
                             MAX_LIMIT,
                         "xray_flux_secondary_6hour_page_cap":
                             MAX_LIMIT,
                         "rtsw_ephemerides_page_cap":
                             MAX_LIMIT,
                         "tracked_satellites_page_cap":
                             MAX_LIMIT,
                         "coordinates_lookup_page_cap": 1,
                         "satellite_catalog_entry_page_cap":
                             1,
                         "solar_edited_events_page_cap":
                             MAX_LIMIT,
                         "small_body_query_page_cap":
                             MAX_LIMIT,
                         "satellite_positions_page_cap": 2,
                         "satellite_catalog_group_page_cap":
                             MAX_LIMIT,
                         "stellar_hosts_page_cap":
                             MAX_LIMIT,
                         "xray_flux_1day_page_cap":
                             MAX_LIMIT,
                         "nearest_planets_page_cap":
                             MAX_LIMIT,
                         "small_body_class_page_cap":
                             MAX_LIMIT,
                         "temperate_planets_page_cap":
                             MAX_LIMIT,
                         "multiplanet_systems_page_cap":
                             MAX_LIMIT,
                         "small_body_group_page_cap":
                             MAX_LIMIT,
                         "hot_jupiters_page_cap":
                             MAX_LIMIT,
                         "binary_star_hosts_page_cap":
                             MAX_LIMIT,
                         "small_body_kind_page_cap":
                             MAX_LIMIT,
                         "eccentric_planets_page_cap":
                             MAX_LIMIT,
                         "super_earth_planets_page_cap":
                             MAX_LIMIT,
                         "imaged_planets_page_cap":
                             MAX_LIMIT,
                         "microlensing_planets_page_cap":
                             MAX_LIMIT,
                         "pulsar_timing_planets_page_cap":
                             MAX_LIMIT,
                         "astrometry_planets_page_cap":
                             MAX_LIMIT,
                         "transit_timing_planets_page_cap":
                             MAX_LIMIT,
                         "eclipse_timing_planets_page_cap":
                             MAX_LIMIT,
                         "orbital_brightness_planets_page_cap":
                             MAX_LIMIT,
                         "observing_plan_kinds":
                             list(_PLAN_KINDS),
                         "pass_hours": f"1..{MAX_PASS_HOURS}",
                         "min_elevation_deg": "0..80",
                         "max_dist_au": "0.001..0.5",
                         "norad_id": f"1..{MAX_NORAD_ID}",
                         "satellite_aliases":
                             sorted(SATELLITE_ALIASES),
                         "passes_returned": MAX_PASSES},
                "provenance": _prov("sky_brief", now,
                                    "local_computed",
                                    rung=None,
                                    network="none claimed")}
    if action == "sources":
        return {"ok": True, "action": "sources",
                "sources": _SOURCES, "rungs": _RUNGS,
                "allowed_hosts": sorted(ALLOWED_HOSTS),
                "satellite_aliases": dict(
                    sorted(SATELLITE_ALIASES.items())),
                "local_actions_no_network": [
                    "status", "sources", "moon", "meteors",
                    "planets", "eclipses", "stars",
                    "constellations", "deep_sky", "sun",
                    "seasons", "conjunctions",
                    "observing_plan"],
                "keys_required": "none; every rung keyless"}
    limit_v = _int("limit", limit, 1, MAX_LIMIT)
    if isinstance(limit_v, dict):
        return limit_v
    try:
        if action == "iss":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            hours_v = _int("hours", hours, 1, MAX_PASS_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            elev_v = _num("min_elevation", min_elevation, 0.0, 80.0)
            if isinstance(elev_v, dict):
                return elev_v
            return _iss(point[0], point[1], hours_v, elev_v,
                        fetch, now, evidence)
        if action == "satellite":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            hours_v = _int("hours", hours, 1, MAX_PASS_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            elev_v = _num("min_elevation", min_elevation, 0.0, 80.0)
            if isinstance(elev_v, dict):
                return elev_v
            alias = None
            alias_id = None
            if query:
                if not isinstance(query, str) \
                        or len(query.strip()) > MAX_QUERY:
                    return _bad(f"query must be a string "
                                f"<= {MAX_QUERY} chars")
                alias = query.strip().lower()
                if alias not in SATELLITE_ALIASES:
                    return _bad(
                        f"unknown satellite alias {alias!r}; "
                        f"known aliases: "
                        f"{sorted(SATELLITE_ALIASES)} — or pass "
                        "norad_id directly")
                alias_id = SATELLITE_ALIASES[alias]
            if norad_id is None and alias_id is None:
                return _bad("satellite needs norad_id or a "
                            "known alias in query ("
                            + ", ".join(sorted(SATELLITE_ALIASES))
                            + ")")
            if norad_id is not None:
                norad_v = _int("norad_id", norad_id, 1,
                               MAX_NORAD_ID)
                if isinstance(norad_v, dict):
                    return norad_v
                if alias_id is not None and alias_id != norad_v:
                    return _bad(
                        f"alias {alias!r} is NORAD {alias_id}, "
                        f"conflicts with norad_id {norad_v}; "
                        "refusing ambiguous object")
            else:
                norad_v = alias_id
            return _satellite(norad_v, alias, point[0], point[1],
                              hours_v, elev_v, fetch, now,
                              evidence)
        if action == "moon":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            return _moon(point[0], point[1], now)
        if action == "meteors":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            days_v = _int("days", days, 1, MAX_METEOR_DAYS)
            if isinstance(days_v, dict):
                return days_v
            return _meteors(days_v, limit_v, point[0], point[1],
                            now)
        if action == "launch_detail":
            candidate = (launch_id or query or "")
            if not isinstance(candidate, str) \
                    or not _LAUNCH_ID_RE.match(candidate.strip()):
                return _bad("launch_id must be a Launch Library "
                            "UUID (xxxxxxxx-xxxx-xxxx-xxxx-"
                            "xxxxxxxxxxxx); refusing "
                            f"{candidate!r}")
            return _launch_detail(candidate.strip().lower(),
                                  fetch, now, evidence)
        if action == "planets":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            if query and (not isinstance(query, str)
                          or len(query.strip()) > MAX_QUERY):
                return _bad(f"query must be a string "
                            f"<= {MAX_QUERY} chars")
            return _planets(query or "", limit_v, point[0],
                            point[1], now)
        if action == "eclipses":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            days_v = _int("days", days, 1, MAX_ECLIPSE_DAYS)
            if isinstance(days_v, dict):
                return days_v
            kind_filter = (query or "").strip().lower() \
                if isinstance(query, str) else None
            if kind_filter not in ("", "solar", "lunar"):
                return _bad("eclipses query must be '', 'solar' "
                            f"or 'lunar', got {query!r}")
            return _eclipses(kind_filter, days_v, limit_v,
                             point[0], point[1], now)
        if action == "stars":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            if query and (not isinstance(query, str)
                          or len(query.strip()) > MAX_QUERY):
                return _bad(f"query must be a string "
                            f"<= {MAX_QUERY} chars")
            return _stars(query or "", limit_v, point[0],
                          point[1], now)
        if action in ("constellations", "deep_sky"):
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            if query and (not isinstance(query, str)
                          or len(query.strip()) > MAX_QUERY):
                return _bad(f"query must be a string "
                            f"<= {MAX_QUERY} chars")
            handler = (_constellations
                       if action == "constellations"
                       else _deep_sky)
            return handler(query or "", limit_v, point[0],
                           point[1], now)
        if action == "sun":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            return _sun(point[0], point[1], now)
        if action == "seasons":
            days_v = _int("days", days, 1, MAX_SEASON_DAYS)
            if isinstance(days_v, dict):
                return days_v
            kind_filter = (query or "").strip().lower() \
                if isinstance(query, str) else None
            if kind_filter not in ("", "equinox", "solstice",
                                   "perihelion", "aphelion"):
                return _bad("seasons query must be '', "
                            "'equinox', 'solstice', "
                            "'perihelion' or 'aphelion', got "
                            f"{query!r}")
            return _seasons(kind_filter, days_v, limit_v, now)
        if action in ("people_in_space", "stations"):
            if query and (not isinstance(query, str)
                          or len(query.strip()) > MAX_QUERY):
                return _bad(f"query must be a string "
                            f"<= {MAX_QUERY} chars")
            handler = (_people_in_space
                       if action == "people_in_space"
                       else _stations)
            return handler(query or "", limit_v, fetch, now,
                           evidence)
        if action == "conjunctions":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            days_v = _int("days", days, 1, MAX_CONJUNCTION_DAYS)
            if isinstance(days_v, dict):
                return days_v
            if sort not in ("date", "dist"):
                return _bad(f"sort must be 'date' or 'dist', "
                            f"got {sort!r}")
            kind_filter = (query or "").strip().lower() \
                if isinstance(query, str) else None
            allowed = ("", "planet", "moon", "sun") + tuple(
                name.lower() for name in PLANET_NAMES)
            if kind_filter not in allowed:
                return _bad(
                    "conjunctions query must be '', 'planet', "
                    "'moon', 'sun' or a planet name, got "
                    f"{query!r}")
            return _conjunctions(kind_filter, days_v, limit_v,
                                 sort, point[0], point[1], now)
        if action == "observing_plan":
            point = _point(latitude, longitude, required=True)
            if isinstance(point, dict):
                return _bad(
                    "observing_plan needs an observer point: "
                    + point["error"])
            kind_filter = (query or "").strip().lower() \
                if isinstance(query, str) else None
            kind_filter = {"planets": "planet",
                           "stars": "star",
                           "constellations": "constellation",
                           "deep sky": "deep_sky"}.get(
                               kind_filter, kind_filter)
            if kind_filter not in ("",) + _PLAN_KINDS:
                return _bad(
                    "observing_plan query must be '' or one "
                    f"of {_PLAN_KINDS}, got {query!r}")
            return _observing_plan(kind_filter, limit_v,
                                   point[0], point[1], now)
        if action == "comets":
            days_v = _int("days", days, 1, MAX_COMET_DAYS)
            if isinstance(days_v, dict):
                return days_v
            dist_v = _num("max_dist_au", max_dist_au,
                          0.001, 0.5)
            if isinstance(dist_v, dict):
                return dist_v
            if sort not in ("date", "dist"):
                return _bad(f"sort must be 'date' or 'dist', "
                            f"got {sort!r}")
            if query and (not isinstance(query, str)
                          or len(query.strip()) > MAX_QUERY):
                return _bad(f"query must be a string "
                            f"<= {MAX_QUERY} chars")
            return _comets(query or "", days_v, limit_v,
                           dist_v, sort, fetch, now, evidence)
        if action == "aurora":
            point = _point(latitude, longitude,
                           required=False)
            if isinstance(point, dict):
                return point
            hours_v = _int("hours", hours, 1,
                           MAX_AURORA_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            return _aurora(hours_v, limit_v, point[0],
                           point[1], fetch, now, evidence)
        if action == "space_weather_alerts":
            days_v = _int("days", days, 1, MAX_ALERT_DAYS)
            if isinstance(days_v, dict):
                return days_v
            kind_filter = (query or "").strip().lower() \
                if isinstance(query, str) else None
            if kind_filter not in _ALERT_FILTERS:
                return _bad(
                    "space_weather_alerts query must be '' "
                    "or one of alert|warning|watch|summary|"
                    f"g|r|s, got {query!r}")
            return _space_weather_alerts(
                kind_filter, days_v, limit_v, fetch, now,
                evidence)
        if action == "launch_windows":
            if query and (not isinstance(query, str)
                          or len(query.strip()) > MAX_QUERY):
                return _bad(f"query must be a string "
                            f"<= {MAX_QUERY} chars")
            return _launch_windows(query or "", limit_v,
                                   fetch, now, evidence)
        if action == "asteroid_detail":
            if not isinstance(query, str) \
                    or not query.strip() \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    "asteroid_detail query must be a "
                    "designation/name string "
                    f"1..{MAX_QUERY} chars")
            return _asteroid_detail(query.strip(), fetch,
                                    now, evidence)
        if action == "solar_wind_detail":
            hours_v = _int("hours", hours, 1,
                           MAX_SOLAR_WIND_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            return _solar_wind_detail(hours_v, limit_v,
                                      fetch, now, evidence)
        if action == "station_passes":
            point = _point(latitude, longitude,
                           required=True)
            if isinstance(point, dict):
                return point
            hours_v = _int("hours", hours, 1,
                           MAX_STATION_PASS_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            elev_v = _num("min_elevation", min_elevation,
                          0.0, 80.0)
            if isinstance(elev_v, dict):
                return elev_v
            return _station_passes(point[0], point[1],
                                   hours_v, elev_v, fetch,
                                   now, evidence)
        if action == "close_approach_detail":
            if not isinstance(query, str) \
                    or not query.strip() \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    "close_approach_detail query must be "
                    "a designation string "
                    f"1..{MAX_QUERY} chars")
            days_v = _int("days", days, 1,
                          MAX_CLOSE_APPROACH_DAYS)
            if isinstance(days_v, dict):
                return days_v
            dist_v = _num("max_dist_au", max_dist_au,
                          0.001, 0.5)
            if isinstance(dist_v, dict):
                return dist_v
            if sort not in ("date", "dist"):
                return _bad(f"sort must be 'date' or 'dist', "
                            f"got {sort!r}")
            return _close_approach_detail(
                query.strip(), days_v, limit_v, dist_v,
                sort, fetch, now, evidence)
        if action == "flare_activity":
            hours_v = _int("hours", hours, 1,
                           MAX_FLARE_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            return _flare_activity(hours_v, limit_v, fetch,
                                   now, evidence)
        if action == "satellite_search":
            if not isinstance(query, str) \
                    or not query.strip() \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    "satellite_search query must be a "
                    "name string "
                    f"1..{MAX_QUERY} chars")
            return _satellite_search(query.strip(), limit_v,
                                     fetch, now, evidence)
        if action == "proton_flux":
            if not isinstance(query, str) \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    "proton_flux query must be an energy "
                    f"band string <= {MAX_QUERY} chars")
            hours_v = _int("hours", hours, 1,
                           MAX_PROTON_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            return _proton_flux(query, hours_v, limit_v,
                                fetch, now, evidence)
        if action == "solar_regions":
            if not isinstance(query, str) \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    "solar_regions query must be a filter "
                    f"string <= {MAX_QUERY} chars")
            if sort not in ("date", "dist", "area",
                            "spots", "region"):
                return _bad(
                    "sort must be 'area', 'spots' or "
                    f"'region', got {sort!r}")
            region_sort = sort if sort in (
                "area", "spots", "region") else "area"
            return _solar_regions(query, limit_v,
                                  region_sort, fetch, now,
                                  evidence)
        if action == "satellite_group":
            if not isinstance(query, str) \
                    or not query.strip() \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    "satellite_group query must be a "
                    "group name string "
                    f"1..{MAX_QUERY} chars")
            return _satellite_group(query, limit_v, fetch,
                                    now, evidence)
        if action == "electron_flux":
            if not isinstance(query, str) \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    "electron_flux query must be an energy "
                    f"band string <= {MAX_QUERY} chars")
            hours_v = _int("hours", hours, 1,
                           MAX_ELECTRON_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            return _electron_flux(query, hours_v, limit_v,
                                  fetch, now, evidence)
        if action == "geomagnetic_dst":
            days_v = _int("days", days, 1, MAX_DST_DAYS)
            if isinstance(days_v, dict):
                return days_v
            return _geomagnetic_dst(days_v, limit_v, fetch,
                                    now, evidence)
        if action == "fireballs":
            days_v = _int("days", days, 1,
                          MAX_FIREBALL_DAYS)
            if isinstance(days_v, dict):
                return days_v
            if sort not in ("date", "energy"):
                return _bad(
                    "sort must be 'date' or 'energy', "
                    f"got {sort!r}")
            return _fireballs(days_v, limit_v, sort, fetch,
                              now, evidence)
        if action == "goes_magnetometer":
            hours_v = _int("hours", hours, 1,
                           MAX_MAGNETOMETER_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            return _goes_magnetometer(
                hours_v, limit_v, fetch, now, evidence)
        if action == "solar_radio_flux":
            if not isinstance(query, str) \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    "solar_radio_flux query must be a "
                    "reporting-schedule string "
                    f"<= {MAX_QUERY} chars")
            days_v = _int("days", days, 1,
                          MAX_RADIO_FLUX_DAYS)
            if isinstance(days_v, dict):
                return days_v
            return _solar_radio_flux(
                query, days_v, limit_v, fetch, now,
                evidence)
        if action == "noaa_scales":
            if not isinstance(query, str) \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    "noaa_scales query must be a view "
                    f"string <= {MAX_QUERY} chars")
            return _noaa_scales(query, limit_v, fetch,
                                now, evidence)
        if action in ("differential_proton_flux",
                      "differential_electron_flux"):
            if not isinstance(query, str) \
                    or len(query.strip()) > MAX_QUERY:
                return _bad(
                    f"{action} query must be a closed-"
                    "vocabulary channel string "
                    f"<= {MAX_QUERY} chars")
            hours_v = _int("hours", hours, 1,
                           MAX_DIFFERENTIAL_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            return _differential_series(
                action, query, hours_v, limit_v, fetch,
                now, evidence)
        if action == "planetary_k_minute":
            hours_v = _int("hours", hours, 1,
                           MAX_K_MINUTE_HOURS)
            if isinstance(hours_v, dict):
                return hours_v
            return _planetary_k_minute(
                hours_v, limit_v, fetch, now, evidence)
        if action == "xray_flare_latest":
            return _xray_flare_latest(fetch, now, evidence)
        if action == "solar_cycle_observed":
            return _solar_cycle_observed(
                limit_v, fetch, now, evidence)
        if action == "solar_cycle_predicted":
            return _solar_cycle_predicted(
                limit_v, fetch, now, evidence)
        if action == "aurora_ovation":
            return _aurora_ovation(
                limit_v, fetch, now, evidence)
        if action == "xray_flares_7day":
            return _xray_flares_7day(
                limit_v, fetch, now, evidence)
        if action == "solar_probabilities":
            return _solar_probabilities(
                limit_v, fetch, now, evidence)
        if action == "xray_flare_latest_secondary":
            return _xray_flare_latest_secondary(
                limit_v, fetch, now, evidence)
        if action == "electron_flux_3day":
            return _electron_flux_3day(
                limit_v, fetch, now, evidence)
        if action == "solar_flux_10cm":
            return _solar_flux_10cm(
                limit_v, fetch, now, evidence)
        if action == "proton_flux_3day":
            return _proton_flux_3day(
                limit_v, fetch, now, evidence)
        if action == "boulder_k_minute":
            return _boulder_k_minute(
                limit_v, fetch, now, evidence)
        if action == "electron_flux_secondary":
            return _electron_flux_secondary(
                limit_v, fetch, now, evidence)
        if action == "proton_flux_secondary":
            return _proton_flux_secondary(
                limit_v, fetch, now, evidence)
        if action == "magnetometer_secondary":
            return _magnetometer_secondary(
                limit_v, fetch, now, evidence)
        if action == "xray_flux_secondary":
            return _xray_flux_secondary(
                limit_v, fetch, now, evidence)
        if action == "differential_electron_flux_3day":
            return _differential_electron_flux_3day(
                limit_v, fetch, now, evidence)
        if action == "magnetometer_3day":
            return _magnetometer_3day(
                limit_v, fetch, now, evidence)
        if action == "differential_proton_flux_secondary":
            return _differential_proton_flux_secondary(
                limit_v, fetch, now, evidence)
        if action == "magnetometer_secondary_3day":
            return _magnetometer_secondary_3day(
                limit_v, fetch, now, evidence)
        if action == "proton_flux_secondary_3day":
            return _proton_flux_secondary_3day(
                limit_v, fetch, now, evidence)
        if action == "differential_electron_flux_secondary":
            return _differential_electron_flux_secondary(
                limit_v, fetch, now, evidence)
        if action == "electron_flux_secondary_3day":
            return _electron_flux_secondary_3day(
                limit_v, fetch, now, evidence)
        if action == "differential_electron_flux_secondary_3day":
            return _differential_electron_flux_secondary_3day(
                limit_v, fetch, now, evidence)
        if action == "xray_flares_7day_secondary":
            return _xray_flares_7day_secondary(
                limit_v, fetch, now, evidence)
        if action == "sentry_impacts":
            return _sentry_impacts(
                limit_v, fetch, now, evidence)
        if action == "scout_neocp":
            return _scout_neocp(
                limit_v, fetch, now, evidence)
        if action == "sunspot_report":
            return _sunspot_report(
                limit_v, fetch, now, evidence)
        if action == "xray_flux_6hour":
            return _xray_flux_6hour(
                limit_v, fetch, now, evidence)
        if action == "proton_flux_6hour":
            return _proton_flux_6hour(
                limit_v, fetch, now, evidence)
        if action == "magnetometer_6hour":
            return _magnetometer_6hour(
                limit_v, fetch, now, evidence)
        if action == "electron_flux_6hour":
            return _electron_flux_6hour(
                limit_v, fetch, now, evidence)
        if action == "differential_electron_flux_6hour":
            return _differential_electron_flux_6hour(
                limit_v, fetch, now, evidence)
        if action == "differential_proton_flux_6hour":
            return _differential_proton_flux_6hour(
                limit_v, fetch, now, evidence)
        if action == "electron_flux_secondary_6hour":
            return _electron_flux_secondary_6hour(
                limit_v, fetch, now, evidence)
        if action == "proton_flux_secondary_6hour":
            return _proton_flux_secondary_6hour(
                limit_v, fetch, now, evidence)
        if action == "magnetometer_secondary_6hour":
            return _magnetometer_secondary_6hour(
                limit_v, fetch, now, evidence)
        if action == \
                "differential_electron_flux_secondary_6hour":
            return _differential_electron_flux_secondary_6hour(
                limit_v, fetch, now, evidence)
        if action == \
                "differential_proton_flux_secondary_6hour":
            return _differential_proton_flux_secondary_6hour(
                limit_v, fetch, now, evidence)
        if action == "xray_flux_secondary_6hour":
            return _xray_flux_secondary_6hour(
                limit_v, fetch, now, evidence)
        if action == "rtsw_ephemerides":
            return _rtsw_ephemerides(
                limit_v, fetch, now, evidence)
        if action == "tracked_satellites":
            return _tracked_satellites(
                limit_v, fetch, now, evidence)
        if action == "coordinates_lookup":
            point = _point(latitude, longitude,
                           required=True)
            if isinstance(point, dict):
                return point
            return _coordinates_lookup(
                point[0], point[1], fetch, now, evidence)
        if action == "satellite_catalog_entry":
            if norad_id is None:
                return _bad(
                    "satellite_catalog_entry needs "
                    "norad_id")
            norad_v = _int("norad_id", norad_id, 1,
                           MAX_NORAD_ID)
            if isinstance(norad_v, dict):
                return norad_v
            return _satellite_catalog_entry(
                norad_v, fetch, now, evidence)
        if action == "solar_edited_events":
            return _solar_edited_events(
                limit_v, fetch, now, evidence)
        if action == "small_body_query":
            return _small_body_query(
                limit_v, fetch, now, evidence)
        if action == "satellite_positions":
            if norad_id is None:
                return _bad(
                    "satellite_positions needs "
                    "norad_id")
            norad_v = _int("norad_id", norad_id, 1,
                           MAX_NORAD_ID)
            if isinstance(norad_v, dict):
                return norad_v
            return _satellite_positions(
                norad_v, fetch, now, evidence)
        if action == "satellite_catalog_group":
            return _satellite_catalog_group(
                query, limit_v, fetch, now, evidence)
        if action == "stellar_hosts":
            return _stellar_hosts(
                limit_v, fetch, now, evidence)
        if action == "xray_flux_1day":
            return _xray_flux_1day(
                limit_v, fetch, now, evidence)
        if action == "nearest_planets":
            return _nearest_planets(
                limit_v, fetch, now, evidence)
        if action == "small_body_class":
            return _small_body_class(
                query, limit_v, fetch, now, evidence)
        if action == "temperate_planets":
            return _temperate_planets(
                limit_v, fetch, now, evidence)
        if action == "multiplanet_systems":
            return _multiplanet_systems(
                limit_v, fetch, now, evidence)
        if action == "small_body_group":
            return _small_body_group(
                query, limit_v, fetch, now, evidence)
        if action == "hot_jupiters":
            return _hot_jupiters(
                limit_v, fetch, now, evidence)
        if action == "binary_star_hosts":
            return _binary_star_hosts(
                limit_v, fetch, now, evidence)
        if action == "small_body_kind":
            return _small_body_kind(
                query, limit_v, fetch, now, evidence)
        if action == "eccentric_planets":
            return _eccentric_planets(
                limit_v, fetch, now, evidence)
        if action == "super_earth_planets":
            return _super_earth_planets(
                limit_v, fetch, now, evidence)
        if action == "imaged_planets":
            return _imaged_planets(
                limit_v, fetch, now, evidence)
        if action == "microlensing_planets":
            return _microlensing_planets(
                limit_v, fetch, now, evidence)
        if action == "pulsar_timing_planets":
            return _pulsar_timing_planets(
                limit_v, fetch, now, evidence)
        if action == "astrometry_planets":
            return _astrometry_planets(
                limit_v, fetch, now, evidence)
        if action == "transit_timing_planets":
            return _transit_timing_planets(
                limit_v, fetch, now, evidence)
        if action == "eclipse_timing_planets":
            return _eclipse_timing_planets(
                limit_v, fetch, now, evidence)
        if action == "orbital_brightness_planets":
            return _orbital_brightness_planets(
                limit_v, fetch, now, evidence)
        if action == "launches":
            return _launches(limit_v, fetch, now, evidence)
        if action == "neo":
            days_v = _int("days", days, 1, MAX_NEO_DAYS)
            if isinstance(days_v, dict):
                return days_v
            dist_v = _num("max_dist_au", max_dist_au, 0.001, 0.5)
            if isinstance(dist_v, dict):
                return dist_v
            if sort not in ("date", "dist"):
                return _bad(f"sort must be 'date' or 'dist', "
                            f"got {sort!r}")
            return _neo(days_v, limit_v, dist_v, sort,
                        fetch, now, evidence)
        if action == "solar":
            return _solar(fetch, now, evidence)
        if action == "exoplanet":
            q = ""
            if query:
                if not isinstance(query, str) \
                        or len(query.strip()) > MAX_QUERY:
                    return _bad(f"query must be a string "
                                f"<= {MAX_QUERY} chars")
                q = query.strip()
            return _exoplanet(q, limit_v, fetch, now, evidence)
        if action == "sky_brief":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            brief: dict[str, Any] = {
                "ok": True, "action": "sky_brief",
                "observer": ({"latitude": point[0],
                              "longitude": point[1]}
                             if point[0] is not None else None),
                "rungs_failed": {},
            }
            lanes = (
                ("iss", lambda: _iss(point[0], point[1], 24, 10.0,
                                     fetch, now, evidence)),
                ("solar", lambda: _solar(fetch, now, evidence)),
                ("neo", lambda: _neo(7, 5, 0.05, "dist",
                                     fetch, now, evidence)),
                ("launches", lambda: _launches(3, fetch, now,
                                               evidence)),
                ("comets", lambda: _comets(
                    "", 180, 3, 0.5, "dist", fetch, now,
                    evidence)),
                ("aurora", lambda: _aurora(
                    48, 8, point[0], point[1], fetch, now,
                    evidence)),
                ("solar_wind_detail",
                 lambda: _solar_wind_detail(
                     1, 5, fetch, now, evidence)),
                ("flare_activity",
                 lambda: _flare_activity(
                     24, 5, fetch, now, evidence)),
                ("proton_flux",
                 lambda: _proton_flux(
                     "", 24, 5, fetch, now, evidence)),
                ("solar_regions",
                 lambda: _solar_regions(
                     "", 5, "area", fetch, now, evidence)),
                ("electron_flux",
                 lambda: _electron_flux(
                     "", 24, 5, fetch, now, evidence)),
                ("geomagnetic_dst",
                 lambda: _geomagnetic_dst(
                     7, 5, fetch, now, evidence)),
                ("fireballs",
                 lambda: _fireballs(
                     365, 5, "date", fetch, now, evidence)),
                ("goes_magnetometer",
                 lambda: _goes_magnetometer(
                     24, 5, fetch, now, evidence)),
                ("solar_radio_flux",
                 lambda: _solar_radio_flux(
                     "all", 30, 5, fetch, now, evidence)),
                ("noaa_scales",
                 lambda: _noaa_scales(
                     "all", 5, fetch, now, evidence)),
                ("differential_proton_flux",
                 lambda: _differential_series(
                     "differential_proton_flux", "all",
                     24, 5, fetch, now, evidence)),
                ("differential_electron_flux",
                 lambda: _differential_series(
                     "differential_electron_flux", "all",
                     24, 5, fetch, now, evidence)),
                ("planetary_k_minute",
                 lambda: _planetary_k_minute(
                     6, 5, fetch, now, evidence)),
                ("xray_flare_latest",
                 lambda: _xray_flare_latest(
                     fetch, now, evidence)),
                ("solar_cycle_observed",
                 lambda: _solar_cycle_observed(
                     5, fetch, now, evidence)),
                ("solar_cycle_predicted",
                 lambda: _solar_cycle_predicted(
                     5, fetch, now, evidence)),
                ("aurora_ovation",
                 lambda: _aurora_ovation(
                     5, fetch, now, evidence)),
                ("xray_flares_7day",
                 lambda: _xray_flares_7day(
                     5, fetch, now, evidence)),
                ("solar_probabilities",
                 lambda: _solar_probabilities(
                     5, fetch, now, evidence)),
                ("xray_flare_latest_secondary",
                 lambda: _xray_flare_latest_secondary(
                     5, fetch, now, evidence)),
                ("electron_flux_3day",
                 lambda: _electron_flux_3day(
                     5, fetch, now, evidence)),
                ("solar_flux_10cm",
                 lambda: _solar_flux_10cm(
                     5, fetch, now, evidence)),
                ("proton_flux_3day",
                 lambda: _proton_flux_3day(
                     5, fetch, now, evidence)),
                ("boulder_k_minute",
                 lambda: _boulder_k_minute(
                     5, fetch, now, evidence)),
                ("electron_flux_secondary",
                 lambda: _electron_flux_secondary(
                     5, fetch, now, evidence)),
                ("proton_flux_secondary",
                 lambda: _proton_flux_secondary(
                     5, fetch, now, evidence)),
                ("magnetometer_secondary",
                 lambda: _magnetometer_secondary(
                     5, fetch, now, evidence)),
                ("xray_flux_secondary",
                 lambda: _xray_flux_secondary(
                     5, fetch, now, evidence)),
                ("differential_electron_flux_3day",
                 lambda: _differential_electron_flux_3day(
                     5, fetch, now, evidence)),
                ("magnetometer_3day",
                 lambda: _magnetometer_3day(
                     5, fetch, now, evidence)),
                ("differential_proton_flux_secondary",
                 lambda: _differential_proton_flux_secondary(
                     5, fetch, now, evidence)),
                ("magnetometer_secondary_3day",
                 lambda: _magnetometer_secondary_3day(
                     5, fetch, now, evidence)),
                ("proton_flux_secondary_3day",
                 lambda: _proton_flux_secondary_3day(
                     5, fetch, now, evidence)),
                ("differential_electron_flux_secondary",
                 lambda: _differential_electron_flux_secondary(
                     5, fetch, now, evidence)),
                ("electron_flux_secondary_3day",
                 lambda: _electron_flux_secondary_3day(
                     5, fetch, now, evidence)),
                ("differential_electron_flux_secondary_3day",
                 lambda: _differential_electron_flux_secondary_3day(
                     5, fetch, now, evidence)),
                ("xray_flares_7day_secondary",
                 lambda: _xray_flares_7day_secondary(
                     5, fetch, now, evidence)),
                ("sentry_impacts",
                 lambda: _sentry_impacts(
                     5, fetch, now, evidence)),
                ("scout_neocp",
                 lambda: _scout_neocp(
                     5, fetch, now, evidence)),
                ("sunspot_report",
                 lambda: _sunspot_report(
                     5, fetch, now, evidence)),
                ("xray_flux_6hour",
                 lambda: _xray_flux_6hour(
                     5, fetch, now, evidence)),
                ("proton_flux_6hour",
                 lambda: _proton_flux_6hour(
                     5, fetch, now, evidence)),
                ("magnetometer_6hour",
                 lambda: _magnetometer_6hour(
                     5, fetch, now, evidence)),
                ("electron_flux_6hour",
                 lambda: _electron_flux_6hour(
                     5, fetch, now, evidence)),
                ("differential_electron_flux_6hour",
                 lambda: _differential_electron_flux_6hour(
                     5, fetch, now, evidence)),
                ("differential_proton_flux_6hour",
                 lambda: _differential_proton_flux_6hour(
                     5, fetch, now, evidence)),
                ("electron_flux_secondary_6hour",
                 lambda: _electron_flux_secondary_6hour(
                     5, fetch, now, evidence)),
                ("proton_flux_secondary_6hour",
                 lambda: _proton_flux_secondary_6hour(
                     5, fetch, now, evidence)),
                ("magnetometer_secondary_6hour",
                 lambda: _magnetometer_secondary_6hour(
                     5, fetch, now, evidence)),
                ("differential_electron_flux_secondary_6hour",
                 lambda:
                     _differential_electron_flux_secondary_6hour(
                         5, fetch, now, evidence)),
                ("differential_proton_flux_secondary_6hour",
                 lambda:
                     _differential_proton_flux_secondary_6hour(
                         5, fetch, now, evidence)),
                ("xray_flux_secondary_6hour",
                 lambda: _xray_flux_secondary_6hour(
                     5, fetch, now, evidence)),
                ("rtsw_ephemerides",
                 lambda: _rtsw_ephemerides(
                     5, fetch, now, evidence)),
                ("tracked_satellites",
                 lambda: _tracked_satellites(
                     5, fetch, now, evidence)),
                ("solar_edited_events",
                 lambda: _solar_edited_events(
                     5, fetch, now, evidence)),
                ("small_body_query",
                 lambda: _small_body_query(
                     5, fetch, now, evidence)),
                ("satellite_catalog_group",
                 lambda: _satellite_catalog_group(
                     "stations", 5, fetch, now,
                     evidence)),
                ("stellar_hosts",
                 lambda: _stellar_hosts(
                     5, fetch, now, evidence)),
                ("xray_flux_1day",
                 lambda: _xray_flux_1day(
                     5, fetch, now, evidence)),
                ("nearest_planets",
                 lambda: _nearest_planets(
                     5, fetch, now, evidence)),
                ("small_body_class",
                 lambda: _small_body_class(
                     "APO", 5, fetch, now, evidence)),
                ("temperate_planets",
                 lambda: _temperate_planets(
                     5, fetch, now, evidence)),
                ("multiplanet_systems",
                 lambda: _multiplanet_systems(
                     5, fetch, now, evidence)),
                ("small_body_group",
                 lambda: _small_body_group(
                     "pha", 5, fetch, now, evidence)),
                ("hot_jupiters",
                 lambda: _hot_jupiters(
                     5, fetch, now, evidence)),
                ("binary_star_hosts",
                 lambda: _binary_star_hosts(
                     5, fetch, now, evidence)),
                ("small_body_kind",
                 lambda: _small_body_kind(
                     "c", 5, fetch, now, evidence)),
                ("eccentric_planets",
                 lambda: _eccentric_planets(
                     5, fetch, now, evidence)),
                ("super_earth_planets",
                 lambda: _super_earth_planets(
                     5, fetch, now, evidence)),
                ("imaged_planets",
                 lambda: _imaged_planets(
                     5, fetch, now, evidence)),
                ("microlensing_planets",
                 lambda: _microlensing_planets(
                     5, fetch, now, evidence)),
                ("pulsar_timing_planets",
                 lambda: _pulsar_timing_planets(
                     5, fetch, now, evidence)),
                ("astrometry_planets",
                 lambda: _astrometry_planets(
                     5, fetch, now, evidence)),
                ("transit_timing_planets",
                 lambda: _transit_timing_planets(
                     5, fetch, now, evidence)),
                ("eclipse_timing_planets",
                 lambda: _eclipse_timing_planets(
                     5, fetch, now, evidence)),
                ("orbital_brightness_planets",
                 lambda: _orbital_brightness_planets(
                     5, fetch, now, evidence)),
            )
            for name, lane in lanes:
                try:
                    brief[name] = lane()
                except Exception as exc:  # noqa: BLE001
                    brief["rungs_failed"][name] = str(exc)[:300]
            if len(brief["rungs_failed"]) == len(lanes):
                return _rung("sky_brief: every rung failed: "
                             + "; ".join(
                                 f"{k}: {v}" for k, v
                                 in brief["rungs_failed"].items()))
            if point[0] is not None:
                try:
                    brief["coordinates_lookup"] = \
                        _coordinates_lookup(
                            point[0], point[1], fetch, now,
                            evidence)
                except Exception as exc:  # noqa: BLE001
                    brief["rungs_failed"][
                        "coordinates_lookup"] = \
                        str(exc)[:300]
            try:
                brief["satellite_catalog_entry"] = \
                    _satellite_catalog_entry(
                        25544, fetch, now, evidence)
            except Exception as exc:  # noqa: BLE001
                brief["rungs_failed"][
                    "satellite_catalog_entry"] = \
                    str(exc)[:300]
            try:
                brief["satellite_positions"] = \
                    _satellite_positions(
                        25544, fetch, now, evidence)
            except Exception as exc:  # noqa: BLE001
                brief["rungs_failed"][
                    "satellite_positions"] = \
                    str(exc)[:300]
            # Local lanes: computed, never a rung; labelled
            # local_computed inside their own provenance.
            brief["moon"] = _moon(point[0], point[1], now)
            brief["meteors"] = _meteors(30, 5, point[0],
                                        point[1], now)
            brief["planets"] = _planets("", 10, point[0],
                                        point[1], now)
            brief["eclipses"] = _eclipses("", 730, 3, point[0],
                                          point[1], now)
            brief["stars"] = _stars("", 10, point[0], point[1],
                                    now)
            brief["constellations"] = _constellations(
                "", 10, point[0], point[1], now)
            brief["deep_sky"] = _deep_sky(
                "", 10, point[0], point[1], now)
            brief["sun"] = _sun(point[0], point[1], now)
            brief["seasons"] = _seasons("", 400, 5, now)
            brief["conjunctions"] = _conjunctions(
                "", 60, 3, "date", point[0], point[1], now)
            if point[0] is not None:
                try:
                    brief["station_passes"] = \
                        _station_passes(
                            point[0], point[1], 24, 10.0,
                            fetch, now, evidence)
                except Exception as exc:  # noqa: BLE001
                    brief["rungs_failed"][
                        "station_passes"] = str(exc)[:300]
                brief["observing_plan"] = _observing_plan(
                    "", 5, point[0], point[1], now)
            else:
                brief["observing_plan"] = {
                    "ok": False,
                    "error_kind": "bad_input",
                    "error": "observing_plan lane needs an "
                             "observer point; none given, "
                             "lane named not faked"}
            brief["provenance"] = _prov("sky_brief", now, evidence)
            return brief
    except Exception as exc:  # noqa: BLE001 - rung named, not faked
        return _rung(f"{action} rung failed: {exc}")
    return _bad(f"unhandled action {action!r}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "space_observatory",
        description=(
            "Space/astronomy department: ISS position + pass "
            "prediction from CelesTrak orbital elements (local "
            "two-body propagation, model limits named; "
            "wheretheiss fallback), upcoming launches (Launch "
            "Library 2), near-Earth object close approaches "
            "(NASA/JPL SBDB), space weather Kp/solar wind/IMF/"
            "alerts (NOAA SWPC), exoplanet search + recent "
            "discoveries (NASA Exoplanet Archive), any satellite "
            "by NORAD id or alias (hubble/tiangong/landsat-9/…) "
            "with passes, local moon phase/position and meteor-"
            "shower calendar (no network, model limits named), "
            "launch detail by UUID, planet positions "
            "(Mercury-Neptune local Keplerian ephemeris), "
            "eclipse candidates (local syzygy/node scan, not "
            "a catalog), bright-star catalog, major-"
            "constellation catalog, bright-Messier deep-sky "
            "catalog, local Sun position with sunrise/"
            "sunset/twilight/day-length, astronomical season "
            "calendar (equinox/solstice/perihelion/aphelion), "
            "people currently in space and space stations "
            "(Launch Library 2), planet/Moon/Sun conjunction "
            "scan, ranked observing plan for tonight, "
            "comet close approaches (NASA/JPL SBDB kind=c), "
            "aurora Kp-forecast blocks with observer "
            "darkness (NOAA SWPC, heuristic named), space "
            "weather alert/watch/warning messages parsed "
            "(NOAA SWPC), launch windows with probability/"
            "weather as published (Launch Library 2 "
            "detailed), asteroid/small-body detail by "
            "designation (NASA/JPL SBDB: orbit class, "
            "elements, MOID, physical parameters), "
            "propagated solar-wind detail series (NOAA "
            "SWPC: speed/density/IMF Bz), ISS+Tiangong+"
            "Hubble station passes for an observer, "
            "close-approach detail for one designation "
            "(NASA/JPL SBDB cad.api), GOES X-ray flare "
            "activity with derived flare class (NOAA "
            "SWPC), satellite name search over CelesTrak "
            "GP elements, GOES integral proton flux with "
            "derived NOAA S-scale (NOAA SWPC), solar "
            "active regions as published (NOAA SWPC), "
            "satellite group catalog over a closed "
            "CelesTrak group allowlist, GOES integral "
            "electron flux with derived charging-"
            "threshold count (NOAA SWPC), Kyoto Dst "
            "geomagnetic index with derived storm "
            "class (NOAA SWPC), fireball/bolide events "
            "as published (NASA/JPL SSD), GOES "
            "magnetometer field as published with "
            "derived mean/range (NOAA SWPC), F10.7 "
            "solar radio flux as published (NOAA "
            "SWPC), NOAA R/S/G scales current/forecast "
            "as published (NOAA SWPC), GOES "
            "differential proton/electron flux by "
            "energy channel as published (NOAA SWPC), "
            "planetary K index 1-minute estimated kp "
            "as published (NOAA SWPC), latest GOES "
            "X-ray flare event as published (NOAA "
            "SWPC), observed/predicted solar cycle "
            "sunspot and F10.7 monthly indices as "
            "published (NOAA SWPC), OVATION aurora "
            "probability grid as published (NOAA "
            "SWPC), GOES 7-day X-ray flare events as "
            "published (NOAA SWPC), daily solar flare/"
            "proton probabilities as published (NOAA "
            "SWPC), GOES secondary latest X-ray flare "
            "as published (NOAA SWPC), GOES integral "
            "electron flux 3-day series as published "
            "(NOAA SWPC), 10cm flux summary as "
            "published (NOAA SWPC), GOES integral "
            "proton flux 3-day series as published "
            "(NOAA SWPC), Boulder K index 1-minute "
            "series as published (NOAA SWPC), GOES "
            "secondary integral electron flux as "
            "published (NOAA SWPC), GOES secondary "
            "integral proton flux as published "
            "(NOAA SWPC), GOES secondary "
            "magnetometer field as published "
            "(NOAA SWPC), GOES secondary X-ray flux "
            "as published (NOAA SWPC), GOES primary "
            "differential electron flux 3-day series "
            "as published (NOAA SWPC), GOES primary "
            "magnetometer 3-day series as published "
            "(NOAA SWPC), GOES secondary differential "
            "proton flux as published (NOAA SWPC), "
            "GOES secondary magnetometer 3-day "
            "series as published (NOAA SWPC), GOES "
            "secondary integral proton flux 3-day "
            "series as published (NOAA SWPC), GOES "
            "secondary differential electron flux "
            "as published (NOAA SWPC), GOES "
            "secondary integral electron flux 3-day "
            "series as published (NOAA SWPC), GOES "
            "secondary differential electron flux "
            "3-day series as published (NOAA SWPC), "
            "GOES secondary 7-day X-ray flare events "
            "as published (NOAA SWPC), NASA/JPL Sentry "
            "impact-monitoring table as published, "
            "NASA/JPL Scout NEOCP candidate table as "
            "published, NOAA SWPC sunspot station "
            "reports as published, GOES primary "
            "6-hour X-ray flux, integral proton flux "
            "and magnetometer series as published "
            "(NOAA SWPC), GOES primary 6-hour "
            "integral electron flux and differential "
            "electron/proton flux series as published "
            "(NOAA SWPC), GOES secondary 6-hour "
            "integral electron/proton flux and "
            "magnetometer series as published "
            "(NOAA SWPC), GOES secondary 6-hour "
            "differential electron/proton flux and "
            "xray flux series as published "
            "NOAA SWPC RTSW ephemerides, wheretheiss "
            "tracked satellites, CelesTrak SATCAT "
            "catalog entry, NOAA SWPC edited solar "
            "events, NASA/JPL SBDB small-body query, "
            "wheretheiss satellite positions, "
            "CelesTrak SATCAT catalog group, NASA "
            "Exoplanet Archive stellar hosts, "
            "GOES X-ray flux 1-day, nearest "
            "planets within 10 pc, SBDB orbit-class "
            "query, temperate planets, multiplanet "
            "systems, SBDB small-body group query "
            "and "
            "coordinates timezone/country lookup "
            "(keyless), "
            "all with observer alt-az where a point is given, "
            "composed sky briefs, "
            "provenance on every row, rung-down named, keyless "
            "rungs only. Plain words: 'where is the iss', 'iss "
            "passes at 6.45, 3.39 next 24 hours', 'where is "
            "hubble', 'satellite 20580 passes at 6.45, 3.39', "
            "'moon phase', 'meteor showers next 60 days', 'next "
            "launches', 'launch detail <uuid>', 'where is "
            "jupiter', 'planets tonight at 6.45, 3.39', 'next "
            "eclipse', 'bright stars at 6.45, 3.39', 'stars in "
            "orion', 'constellations tonight at 6.45, 3.39', "
            "'deep sky tonight at 6.45, 3.39', 'messier 31', "
            "'sunrise at 6.45, 3.39', 'next solstice', "
            "'who is in space', 'space stations', "
            "'conjunctions next 90 days', 'observing plan "
            "at 6.45, 3.39', 'comets near earth next 180 "
            "days', 'aurora tonight at 64.1, -21.9', "
            "'space weather alerts', 'launch windows', "
            "'asteroid 99942', 'solar wind last 1 hours', "
            "'station passes at 6.45, 3.39', "
            "'close approaches for 99942 next 366 days', "
            "'solar flares last 24 hours', "
            "'satellite search goes', "
            "'proton flux last 24 hours', 'solar regions', "
            "'satellite group stations', "
            "'electron flux last 24 hours', "
            "'dst index last 7 days', "
            "'fireballs last 365 days', "
            "'goes magnetometer last 24 hours', "
            "'solar radio flux last 30 days', "
            "'noaa scales', "
            "'differential proton flux last 24 hours', "
            "'differential electron flux last 24 hours', "
            "'planetary k index minute last 6 hours', "
            "'latest xray flare', "
            "'solar cycle observed', "
            "'solar cycle predicted', "
            "'aurora ovation', "
            "'xray flares 7 day', "
            "'solar probabilities', "
            "'secondary xray flare latest', "
            "'electron flux 3 day', "
            "'10cm flux summary', "
            "'proton flux 3 day', "
            "'boulder k index minute', "
            "'secondary electron flux', "
            "'secondary proton flux', "
            "'secondary magnetometer', "
            "'secondary xray flux', "
            "'differential electron flux 3 day', "
            "'magnetometer 3 day', "
            "'secondary differential proton flux', "
            "'secondary magnetometer 3 day', "
            "'secondary proton flux 3 day', "
            "'secondary differential electron flux', "
            "'secondary electron flux 3 day', "
            "'secondary differential electron flux 3 day', "
            "'secondary xray flares 7 day', "
            "'sentry impacts', 'scout neocp', "
            "'sunspot report', "
            "'xray flux 6 hour', "
            "'proton flux 6 hour', "
            "'magnetometer 6 hour', "
            "'electron flux 6 hour', "
            "'differential electron flux 6 hour', "
            "'differential proton flux 6 hour', "
            "'secondary electron flux 6 hour', "
            "'secondary proton flux 6 hour', "
            "'secondary magnetometer 6 hour', "
            "'secondary differential electron flux 6 hour', "
            "'secondary differential proton flux 6 hour', "
            "'secondary xray flux 6 hour', "
            "'rtsw ephemerides', "
            "'tracked satellites', "
            "'coordinates lookup 6.45, 3.39', "
            "'satellite catalog entry 25544', "
            "'solar edited events', "
            "'small body query', "
            "'satellite positions 25544', "
            "'satellite catalog group stations', "
            "'stellar hosts', "
            "'xray flux 1 day', "
            "'nearest planets', "
            "'small body class apo', "
            "'temperate planets', "
            "'multiplanet systems', "
            "'small body group pha', "
            "'transit timing planets', "
            "'eclipse timing planets', "
            "'orbital brightness planets', "
            "'asteroids near earth', 'space weather', "
            "'exoplanets for TRAPPIST-1'. Actions: status|"
            "sources|iss|launches|neo|solar|exoplanet|sky_brief|"
            "satellite|moon|meteors|launch_detail|planets|"
            "eclipses|stars|constellations|deep_sky|sun|"
            "seasons|people_in_space|stations|conjunctions|"
            "observing_plan|comets|aurora|"
            "space_weather_alerts|launch_windows|"
            "asteroid_detail|solar_wind_detail|"
            "station_passes|close_approach_detail|"
            "flare_activity|satellite_search|proton_flux|"
            "solar_regions|satellite_group|electron_flux|"
            "geomagnetic_dst|fireballs|"
            "goes_magnetometer|solar_radio_flux|"
            "noaa_scales|differential_proton_flux|"
            "differential_electron_flux|"
            "planetary_k_minute|xray_flare_latest|"
            "solar_cycle_observed|"
            "solar_cycle_predicted|aurora_ovation|"
            "xray_flares_7day|solar_probabilities|"
            "xray_flare_latest_secondary|"
            "electron_flux_3day|solar_flux_10cm|"
            "proton_flux_3day|boulder_k_minute|"
            "electron_flux_secondary|"
            "proton_flux_secondary|"
            "magnetometer_secondary|"
            "xray_flux_secondary|"
            "differential_electron_flux_3day|"
            "magnetometer_3day|"
            "differential_proton_flux_secondary|"
            "magnetometer_secondary_3day|"
            "proton_flux_secondary_3day|"
            "differential_electron_flux_secondary|"
            "electron_flux_secondary_3day|"
            "differential_electron_flux_secondary_3day|"
            "xray_flares_7day_secondary|"
            "sentry_impacts|scout_neocp|"
            "sunspot_report|"
            "xray_flux_6hour|proton_flux_6hour|"
            "magnetometer_6hour|"
            "electron_flux_6hour|"
            "differential_electron_flux_6hour|"
            "differential_proton_flux_6hour|"
            "electron_flux_secondary_6hour|"
            "proton_flux_secondary_6hour|"
            "magnetometer_secondary_6hour|"
            "differential_electron_flux_secondary_6hour|"
            "differential_proton_flux_secondary_6hour|"
            "xray_flux_secondary_6hour|"
            "rtsw_ephemerides|tracked_satellites|"
            "coordinates_lookup|"
            "satellite_catalog_entry|"
            "solar_edited_events|small_body_query|"
            "satellite_positions|"
            "satellite_catalog_group|stellar_hosts|"
            "xray_flux_1day|nearest_planets|"
            "small_body_class|temperate_planets|"
            "multiplanet_systems|small_body_group|"
            "hot_jupiters|binary_star_hosts|"
            "small_body_kind|eccentric_planets|"
            "super_earth_planets|imaged_planets|"
            "microlensing_planets|"
            "pulsar_timing_planets|"
            "astrometry_planets|"
            "transit_timing_planets|"
            "eclipse_timing_planets|"
            "orbital_brightness_planets|ask."),
        capability=Capability.NET_OUT,
        action_capabilities={
            "status": Capability.MEM_READ,
            "sources": Capability.MEM_READ,
            "iss": Capability.NET_OUT,
            "launches": Capability.NET_OUT,
            "neo": Capability.NET_OUT,
            "solar": Capability.NET_OUT,
            "exoplanet": Capability.NET_OUT,
            "sky_brief": Capability.NET_OUT,
            "satellite": Capability.NET_OUT,
            "moon": Capability.MEM_READ,
            "meteors": Capability.MEM_READ,
            "launch_detail": Capability.NET_OUT,
            "planets": Capability.MEM_READ,
            "eclipses": Capability.MEM_READ,
            "stars": Capability.MEM_READ,
            "constellations": Capability.MEM_READ,
            "deep_sky": Capability.MEM_READ,
            "sun": Capability.MEM_READ,
            "seasons": Capability.MEM_READ,
            "people_in_space": Capability.NET_OUT,
            "stations": Capability.NET_OUT,
            "conjunctions": Capability.MEM_READ,
            "observing_plan": Capability.MEM_READ,
            "comets": Capability.NET_OUT,
            "aurora": Capability.NET_OUT,
            "space_weather_alerts": Capability.NET_OUT,
            "launch_windows": Capability.NET_OUT,
            "asteroid_detail": Capability.NET_OUT,
            "solar_wind_detail": Capability.NET_OUT,
            "station_passes": Capability.NET_OUT,
            "close_approach_detail": Capability.NET_OUT,
            "flare_activity": Capability.NET_OUT,
            "satellite_search": Capability.NET_OUT,
            "proton_flux": Capability.NET_OUT,
            "solar_regions": Capability.NET_OUT,
            "satellite_group": Capability.NET_OUT,
            "electron_flux": Capability.NET_OUT,
            "geomagnetic_dst": Capability.NET_OUT,
            "fireballs": Capability.NET_OUT,
            "goes_magnetometer": Capability.NET_OUT,
            "solar_radio_flux": Capability.NET_OUT,
            "noaa_scales": Capability.NET_OUT,
            "differential_proton_flux": Capability.NET_OUT,
            "differential_electron_flux": Capability.NET_OUT,
            "planetary_k_minute": Capability.NET_OUT,
            "xray_flare_latest": Capability.NET_OUT,
            "solar_cycle_observed": Capability.NET_OUT,
            "solar_cycle_predicted": Capability.NET_OUT,
            "aurora_ovation": Capability.NET_OUT,
            "xray_flares_7day": Capability.NET_OUT,
            "solar_probabilities": Capability.NET_OUT,
            "xray_flare_latest_secondary": Capability.NET_OUT,
            "electron_flux_3day": Capability.NET_OUT,
            "solar_flux_10cm": Capability.NET_OUT,
            "proton_flux_3day": Capability.NET_OUT,
            "boulder_k_minute": Capability.NET_OUT,
            "electron_flux_secondary": Capability.NET_OUT,
            "proton_flux_secondary": Capability.NET_OUT,
            "magnetometer_secondary": Capability.NET_OUT,
            "xray_flux_secondary": Capability.NET_OUT,
            "differential_electron_flux_3day": Capability.NET_OUT,
            "magnetometer_3day": Capability.NET_OUT,
            "differential_proton_flux_secondary": Capability.NET_OUT,
            "magnetometer_secondary_3day": Capability.NET_OUT,
            "proton_flux_secondary_3day": Capability.NET_OUT,
            "differential_electron_flux_secondary": Capability.NET_OUT,
            "electron_flux_secondary_3day": Capability.NET_OUT,
            "differential_electron_flux_secondary_3day": Capability.NET_OUT,
            "xray_flares_7day_secondary": Capability.NET_OUT,
            "sentry_impacts": Capability.NET_OUT,
            "scout_neocp": Capability.NET_OUT,
            "sunspot_report": Capability.NET_OUT,
            "xray_flux_6hour": Capability.NET_OUT,
            "proton_flux_6hour": Capability.NET_OUT,
            "magnetometer_6hour": Capability.NET_OUT,
            "electron_flux_6hour": Capability.NET_OUT,
            "differential_electron_flux_6hour": Capability.NET_OUT,
            "differential_proton_flux_6hour": Capability.NET_OUT,
            "electron_flux_secondary_6hour": Capability.NET_OUT,
            "proton_flux_secondary_6hour": Capability.NET_OUT,
            "magnetometer_secondary_6hour": Capability.NET_OUT,
            "differential_electron_flux_secondary_6hour": Capability.NET_OUT,
            "differential_proton_flux_secondary_6hour": Capability.NET_OUT,
            "xray_flux_secondary_6hour": Capability.NET_OUT,
            "rtsw_ephemerides": Capability.NET_OUT,
            "tracked_satellites": Capability.NET_OUT,
            "coordinates_lookup": Capability.NET_OUT,
            "satellite_catalog_entry":
                Capability.NET_OUT,
            "solar_edited_events": Capability.NET_OUT,
            "small_body_query": Capability.NET_OUT,
            "satellite_positions": Capability.NET_OUT,
            "satellite_catalog_group":
                Capability.NET_OUT,
            "stellar_hosts": Capability.NET_OUT,
            "xray_flux_1day": Capability.NET_OUT,
            "nearest_planets": Capability.NET_OUT,
            "small_body_class": Capability.NET_OUT,
            "temperate_planets": Capability.NET_OUT,
            "multiplanet_systems": Capability.NET_OUT,
            "small_body_group": Capability.NET_OUT,
            "hot_jupiters": Capability.NET_OUT,
            "binary_star_hosts": Capability.NET_OUT,
            "small_body_kind": Capability.NET_OUT,
            "eccentric_planets": Capability.NET_OUT,
            "super_earth_planets": Capability.NET_OUT,
            "imaged_planets": Capability.NET_OUT,
            "microlensing_planets": Capability.NET_OUT,
            "pulsar_timing_planets": Capability.NET_OUT,
            "astrometry_planets": Capability.NET_OUT,
            "transit_timing_planets": Capability.NET_OUT,
            "eclipse_timing_planets": Capability.NET_OUT,
            "orbital_brightness_planets":
                Capability.NET_OUT,
            "ask": Capability.NET_OUT,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["geo.point", "text.query", "time.range"],
            "outputs": ["space.iss", "space.launches",
                        "space.neo", "space.solar",
                        "space.exoplanet", "space.sky_brief",
                        "space.satellite", "space.moon",
                        "space.meteors", "space.launch_detail",
                        "space.planets", "space.eclipses",
                        "space.stars", "space.constellations",
                        "space.deep_sky", "space.sun",
                        "space.seasons",
                        "space.people_in_space",
                        "space.stations",
                        "space.conjunctions",
                        "space.observing_plan",
                        "space.comets", "space.aurora",
                        "space.space_weather_alerts",
                        "space.launch_windows",
                        "space.asteroid_detail",
                        "space.solar_wind_detail",
                        "space.station_passes",
                        "space.close_approach_detail",
                        "space.flare_activity",
                        "space.satellite_search",
                        "space.proton_flux",
                        "space.solar_regions",
                        "space.satellite_group",
                        "space.electron_flux",
                        "space.geomagnetic_dst",
                        "space.fireballs",
                        "space.goes_magnetometer",
                        "space.solar_radio_flux",
                        "space.noaa_scales",
                        "space.differential_proton_flux",
                        "space.differential_electron_flux",
                        "space.planetary_k_minute",
                        "space.xray_flare_latest",
                        "space.solar_cycle_observed",
                        "space.solar_cycle_predicted",
                        "space.aurora_ovation",
                        "space.xray_flares_7day",
                        "space.solar_probabilities",
                        "space.xray_flare_latest_secondary",
                        "space.electron_flux_3day",
                        "space.solar_flux_10cm",
                        "space.proton_flux_3day",
                        "space.boulder_k_minute",
                        "space.electron_flux_secondary",
                        "space.proton_flux_secondary",
                        "space.magnetometer_secondary",
                        "space.xray_flux_secondary",
                        "space.differential_electron_flux_3day",
                        "space.magnetometer_3day",
                        "space.differential_proton_flux_secondary",
                        "space.magnetometer_secondary_3day",
                        "space.proton_flux_secondary_3day",
                        "space.differential_electron_flux_secondary",
                        "space.electron_flux_secondary_3day",
                        "space.differential_electron_flux_secondary_3day",
                        "space.xray_flares_7day_secondary",
                        "space.sentry_impacts",
                        "space.scout_neocp",
                        "space.sunspot_report",
                        "space.xray_flux_6hour",
                        "space.proton_flux_6hour",
                        "space.magnetometer_6hour",
                        "space.electron_flux_6hour",
                        "space.differential_electron_flux_6hour",
                        "space.differential_proton_flux_6hour",
                        "space.electron_flux_secondary_6hour",
                        "space.proton_flux_secondary_6hour",
                        "space.magnetometer_secondary_6hour",
                        "space.differential_electron_flux_secondary_6hour",
                        "space.differential_proton_flux_secondary_6hour",
                        "space.xray_flux_secondary_6hour",
                        "space.rtsw_ephemerides",
                        "space.tracked_satellites",
                        "space.coordinates_lookup",
                        "space.satellite_catalog_entry",
                        "space.solar_edited_events",
                        "space.small_body_query",
                        "space.satellite_positions",
                        "space.satellite_catalog_group",
                        "space.stellar_hosts",
                        "space.xray_flux_1day",
                        "space.nearest_planets",
                        "space.small_body_class",
                        "space.temperate_planets",
                        "space.multiplanet_systems",
                        "space.small_body_group",
                        "space.hot_jupiters",
                        "space.binary_star_hosts",
                        "space.small_body_kind",
                        "space.eccentric_planets",
                        "space.super_earth_planets",
                        "space.imaged_planets",
                        "space.microlensing_planets",
                        "space.pulsar_timing_planets",
                        "space.astrometry_planets",
                        "space.transit_timing_planets",
                        "space.eclipse_timing_planets",
                        "space.orbital_brightness_planets"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|sources|iss|launches|neo|"
                      "solar|exoplanet|sky_brief|satellite|"
                      "moon|meteors|launch_detail|planets|"
                      "eclipses|stars|constellations|"
                      "deep_sky|sun|seasons|people_in_space|"
                      "stations|conjunctions|observing_plan|"
                      "comets|aurora|space_weather_alerts|"
                      "launch_windows|asteroid_detail|"
                      "solar_wind_detail|station_passes|"
                      "close_approach_detail|flare_activity|"
                      "satellite_search|proton_flux|"
                      "solar_regions|satellite_group|"
                      "electron_flux|geomagnetic_dst|"
                      "fireballs|goes_magnetometer|"
                      "solar_radio_flux|noaa_scales|"
                      "differential_proton_flux|"
                      "differential_electron_flux|"
                      "planetary_k_minute|"
                      "xray_flare_latest|"
                      "solar_cycle_observed|"
                      "solar_cycle_predicted|"
                      "aurora_ovation|xray_flares_7day|"
                      "solar_probabilities|"
                      "xray_flare_latest_secondary|"
                      "electron_flux_3day|"
                      "solar_flux_10cm|"
                      "proton_flux_3day|boulder_k_minute|"
                      "electron_flux_secondary|"
                      "proton_flux_secondary|"
                      "magnetometer_secondary|"
                      "xray_flux_secondary|"
                      "differential_electron_flux_3day|"
                      "magnetometer_3day|"
                      "differential_proton_flux_secondary|"
                      "magnetometer_secondary_3day|"
                      "proton_flux_secondary_3day|"
                      "differential_electron_flux_secondary|"
                      "electron_flux_secondary_3day|"
                      "differential_electron_flux_secondary_3day|"
                      "xray_flares_7day_secondary|"
                      "sentry_impacts|scout_neocp|"
                      "sunspot_report|"
                      "xray_flux_6hour|proton_flux_6hour|"
                      "magnetometer_6hour|"
                      "electron_flux_6hour|"
                      "differential_electron_flux_6hour|"
                      "differential_proton_flux_6hour|"
                      "electron_flux_secondary_6hour|"
                      "proton_flux_secondary_6hour|"
                      "magnetometer_secondary_6hour|"
                      "differential_electron_flux_secondary_6hour|"
                      "differential_proton_flux_secondary_6hour|"
                      "xray_flux_secondary_6hour|"
                      "rtsw_ephemerides|"
                      "tracked_satellites|"
                      "coordinates_lookup|"
                      "satellite_catalog_entry|"
                      "solar_edited_events|"
                      "small_body_query|"
                      "satellite_positions|"
                      "satellite_catalog_group|"
                      "stellar_hosts|"
                      "xray_flux_1day|nearest_planets|"
                      "small_body_class|"
                      "temperate_planets|"
                      "multiplanet_systems|"
                      "small_body_group|"
                      "hot_jupiters|binary_star_hosts|"
                      "small_body_kind|"
                      "eccentric_planets|"
                      "super_earth_planets|"
                      "imaged_planets|"
                      "microlensing_planets|"
                      "pulsar_timing_planets|"
                      "astrometry_planets|"
                      "transit_timing_planets|"
                      "eclipse_timing_planets|"
                      "orbital_brightness_planets|ask",
            "query": "str — exoplanet host/planet search, "
                     "satellite alias, planet name, eclipse "
                     "kind solar|lunar, star/constellation/"
                     "deep-sky search, season kind "
                     "equinox|solstice|perihelion|aphelion, "
                     "people/station page filter, conjunction "
                     "kind planet|moon|sun or planet name, "
                     "observing-plan kind planet|moon|star|"
                     "deep_sky|constellation, comet "
                     "designation/fullname filter, alert "
                     "class alert|warning|watch|summary or "
                     "scale family g|r|s, or launch-window "
                     "page filter, or asteroid "
                     "designation/name for asteroid_detail "
                     "or close_approach_detail, or name "
                     "search for satellite_search, "
                     "energy band for proton_flux "
                     "(>=10 MeV default), region filter "
                     "for solar_regions, or closed-"
                     "allowlist group for satellite_group, "
                     "energy band for electron_flux "
                     "(>=2 MeV only), reporting schedule "
                     "for solar_radio_flux "
                     "all|morning|noon|afternoon, view "
                     "for noaa_scales "
                     "all|current|yesterday|forecast, "
                     "channel for "
                     "differential_proton_flux, energy "
                     "keV for "
                     "differential_electron_flux "
                     "(<=200 chars)",
            "text": "str — plain words for ask",
            "latitude": "float — observer -90..90",
            "longitude": "float — observer -180..180",
            "days": "int — NEO window 1..60, meteors/"
                    "conjunctions/comets/"
                    "close_approach_detail 1..366, alerts "
                    "1..30, eclipses/seasons 1..1095",
            "limit": "int — page size 1..25",
            "hours": "int — pass/aurora horizon 1..72, "
                     "flare_activity/proton_flux window "
                    "1..24, "
                     "solar_wind_detail window 1 (1-hour product; longer series exceeds rung cap, refused named)",
            "min_elevation": "float — pass elevation floor 0..80",
            "max_dist_au": "float — NEO/comet distance cap "
                           "0.001..0.5",
            "sort": "str — neo/comets/conjunctions sort "
                    "date|dist (dist = closest); "
                    "solar_regions sort area|spots|region; "
                    "fireballs sort date|energy",
            "norad_id": "int — satellite NORAD id 1..999999",
            "launch_id": "str — Launch Library launch UUID",
        },
        examples=["where is the iss",
                  "iss passes at 6.45, 3.39 next 24 hours",
                  "where is hubble",
                  "satellite 20580 passes at 6.45, 3.39",
                  "moon phase",
                  "meteor showers next 60 days",
                  "where is jupiter",
                  "planets tonight at 6.45, 3.39",
                  "next eclipse",
                  "bright stars at 6.45, 3.39",
                  "stars in orion",
                  "constellations tonight at 6.45, 3.39",
                  "deep sky tonight at 6.45, 3.39",
                  "messier 31",
                  "sunrise at 6.45, 3.39",
                  "next solstice",
                  "who is in space",
                  "space stations",
                  "conjunctions next 90 days",
                  "observing plan at 6.45, 3.39",
                  "comets near earth next 180 days",
                  "aurora tonight at 64.1, -21.9",
                  "space weather alerts",
                  "launch windows",
                  "next launches",
                  "asteroids near earth next 14 days",
                  "space weather",
                  "exoplanets for TRAPPIST-1",
                  "sky brief at 6.45, 3.39",
                  "close approaches for 99942 next 366 days",
                  "solar flares last 24 hours",
                  "satellite search goes",
                  "proton flux last 24 hours",
                  "solar regions",
                  "satellite group stations",
                  "electron flux last 24 hours",
                  "dst index last 7 days",
                  "fireballs last 365 days",
                  "goes magnetometer last 24 hours",
                  "solar radio flux last 30 days",
                  "noaa scales",
                  "differential proton flux last 24 hours",
                  "differential electron flux last 24 hours",
                  "planetary k index minute last 6 hours",
                  "latest xray flare",
                  "solar cycle observed",
                  "solar cycle predicted",
                  "aurora ovation",
                  "xray flares 7 day",
                  "solar probabilities"],
    )
    def space_observatory_tool(
            action: str = "status", query: str = "",
            text: str = "", latitude: Any = None,
            longitude: Any = None, days: Any = 14,
            limit: Any = 10, hours: Any = 24,
            min_elevation: Any = 10, max_dist_au: Any = 0.05,
            sort: str = "date", norad_id: Any = None,
            launch_id: str = "") -> dict[str, Any]:
        return space_observatory(
            action=action, query=query, text=text,
            latitude=latitude, longitude=longitude, days=days,
            limit=limit, hours=hours,
            min_elevation=min_elevation,
            max_dist_au=max_dist_au, sort=sort,
            norad_id=norad_id, launch_id=launch_id)
