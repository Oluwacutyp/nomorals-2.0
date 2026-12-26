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
- ``ask`` — plain words: "where is the iss", "iss passes at
  6.45, 3.39 next 24 hours", "next launches", "asteroids near
  earth next 14 days", "space weather", "exoplanets for
  TRAPPIST-1", "sky brief at 6.45, 3.39".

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
           "propagate_iss", "kepler_eccentric_anomaly"]

ACTIONS = ("status", "sources", "iss", "launches", "neo",
           "solar", "exoplanet", "sky_brief", "ask")
MAX_LIMIT = 25
MAX_QUERY = 200
MAX_NEO_DAYS = 60
MAX_PASS_HOURS = 72
MAX_PASSES = 10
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


# ------------------------------------------------------------------ ask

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
                "'iss passes at 6.45, 3.39 next 24 hours', 'next "
                "launches', 'asteroids near earth next 14 days', "
                "'space weather', 'exoplanets for TRAPPIST-1', "
                "'sky brief at 6.45, 3.39'")


# ----------------------------------------------------------------- main

def space_observatory(
    action: str = "status", query: str = "", text: str = "",
    latitude: Any = None, longitude: Any = None,
    days: Any = 14, limit: Any = 10, hours: Any = 24,
    min_elevation: Any = 10, max_dist_au: Any = 0.05,
    sort: str = "date",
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
                         "pass_hours": f"1..{MAX_PASS_HOURS}",
                         "min_elevation_deg": "0..80",
                         "max_dist_au": "0.001..0.5",
                         "passes_returned": MAX_PASSES},
                "provenance": _prov("sky_brief", now,
                                    "local_computed",
                                    rung=None,
                                    network="none claimed")}
    if action == "sources":
        return {"ok": True, "action": "sources",
                "sources": _SOURCES, "rungs": _RUNGS,
                "allowed_hosts": sorted(ALLOWED_HOSTS),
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
            "discoveries (NASA Exoplanet Archive), composed sky "
            "briefs, provenance on every row, rung-down named, "
            "keyless rungs only. Plain words: 'where is the "
            "iss', 'iss passes at 6.45, 3.39 next 24 hours', "
            "'next launches', 'asteroids near earth', 'space "
            "weather', 'exoplanets for TRAPPIST-1'. Actions: "
            "status|sources|iss|launches|neo|solar|exoplanet|"
            "sky_brief|ask."),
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
            "ask": Capability.NET_OUT,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["geo.point", "text.query", "time.range"],
            "outputs": ["space.iss", "space.launches",
                        "space.neo", "space.solar",
                        "space.exoplanet", "space.sky_brief"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|sources|iss|launches|neo|"
                      "solar|exoplanet|sky_brief|ask",
            "query": "str — exoplanet host/planet search "
                     "(<=200 chars)",
            "text": "str — plain words for ask",
            "latitude": "float — observer -90..90",
            "longitude": "float — observer -180..180",
            "days": "int — NEO window 1..60",
            "limit": "int — page size 1..25",
            "hours": "int — ISS pass window 1..72",
            "min_elevation": "float — pass elevation floor 0..80",
            "max_dist_au": "float — NEO distance cap 0.001..0.5",
            "sort": "str — neo sort date|dist",
        },
        examples=["where is the iss",
                  "iss passes at 6.45, 3.39 next 24 hours",
                  "next launches",
                  "asteroids near earth next 14 days",
                  "space weather",
                  "exoplanets for TRAPPIST-1",
                  "sky brief at 6.45, 3.39"],
    )
    def space_observatory_tool(
            action: str = "status", query: str = "",
            text: str = "", latitude: Any = None,
            longitude: Any = None, days: Any = 14,
            limit: Any = 10, hours: Any = 24,
            min_elevation: Any = 10, max_dist_au: Any = 0.05,
            sort: str = "date") -> dict[str, Any]:
        return space_observatory(
            action=action, query=query, text=text,
            latitude=latitude, longitude=longitude, days=days,
            limit=limit, hours=hours,
            min_elevation=min_elevation,
            max_dist_au=max_dist_au, sort=sort)
