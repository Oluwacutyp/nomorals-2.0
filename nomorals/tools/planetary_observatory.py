"""Planetary observatory: Earth-systems intelligence for Devon.

Nomorals had weather, maps, location, travel and research, but no
Earth-systems department: no seismic, climate-archive, air-quality,
biodiversity/species, or sun/moon surface anywhere in the tree.
This organ is that department, composed from keyless public rungs
with provenance on every row and rung-down named, never invented:

- ``status`` / ``sources`` — rung vocabulary, caps, no network.
- ``earthquakes`` — USGS GeoJSON query around a point (or global
  when no point is given), magnitude/distance/depth per event.
- ``air_quality`` — Open-Meteo air-quality current + next-24h peak
  AQI/PM2.5/PM10/ozone/NO2 for a point.
- ``climate`` — Open-Meteo ERA5 archive daily aggregates for a
  period, optionally differenced against a baseline period.
- ``species`` — GBIF species search (the pakidev ``animal`` floor,
  exceeded: full taxonomy, rank, status, occurrence-backed keys).
- ``sky`` — local deterministic sun/moon: sunrise/sunset UTC,
  day length, solar declination, moon age/phase/illumination.
  Labelled approximation, not ephemeris-grade.
- ``place_brief`` — earthquakes + air + sky composed for one point;
  a failed rung is named in ``rungs_failed``, never silent.
- ``ask`` — plain words: "earthquakes near 6.45, 3.39",
  "air quality at 6.45, 3.39", "animal search for red panda",
  "sunrise and moon at 6.45, 3.39 on 2026-12-25",
  "climate at 6.45, 3.39 from 2020-01-01 to 2020-12-31".

Caps refuse named, never clamp. Network rungs are allowlist-host
only, size-capped, timed out, and injectable for tests.
"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

__all__ = ["planetary_observatory", "parse_ask", "register",
           "ACTIONS", "strict_number"]

ACTIONS = ("status", "sources", "earthquakes", "air_quality",
           "climate", "species", "sky", "place_brief", "ask")
MAX_LIMIT = 50
MAX_QUERY = 200
ALLOWED_HOSTS = frozenset({
    "earthquake.usgs.gov",
    "air-quality-api.open-meteo.com",
    "archive-api.open-meteo.com",
    "api.gbif.org",
})
CANDIDATE_WINDOW = 100  # GBIF rerank window; paging lives inside it
ERA5_START = date(1940, 1, 1)  # ERA5 archive floor
COVERAGE_MIN = 0.8  # below this a climate delta is refused, named
_SOURCES = {
    "status": "local observatory registry (no network)",
    "sources": "local observatory registry (no network)",
    "place_brief": "composed: USGS + Open-Meteo + local sky",
    "ask": "plain-word router over observatory rungs",
    "earthquakes": "USGS Earthquake Catalog GeoJSON (keyless)",
    "air_quality": "Open-Meteo air-quality API (keyless)",
    "climate": "Open-Meteo ERA5 archive API (keyless)",
    "species": "GBIF species search API (keyless)",
    "sky": "local deterministic solar/lunar approximation",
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


def _date(name: str, value: Any) -> date | dict:
    if not isinstance(value, str) or not value.strip():
        return _bad(f"{name} must be an ISO date string")
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return _bad(f"{name} must be YYYY-MM-DD, got {value!r}")


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) \
        and not isinstance(value, bool) and math.isfinite(value)


def _schema(msg: str) -> ValueError:
    # Schema drift / truncated-but-valid JSON is a rung failure,
    # never fabricated calm (Breaker F1).
    return ValueError(f"rung schema drift: {msg}")


def strict_number(name: str, raw: Any, *, integer: bool = False):
    """Endpoint casting that refuses, never clamps (Breaker F8).

    Booleans and non-integral floats for integer fields are refused
    instead of silently becoming 1.0 / truncating 7.9 to 7.
    """
    if isinstance(raw, bool):
        raise ValueError(f"{name} must be a number, got {raw!r}")
    if integer:
        if isinstance(raw, int):
            return raw
        if isinstance(raw, float) and math.isfinite(raw) \
                and raw.is_integer():
            return int(raw)
        if isinstance(raw, str) and re.fullmatch(r"-?\d+", raw.strip()):
            return int(raw.strip())
        raise ValueError(f"{name} must be an integer, got {raw!r}")
    if _is_num(raw):
        return float(raw)
    if isinstance(raw, str):
        try:
            value = float(raw.strip())
        except ValueError:
            raise ValueError(
                f"{name} must be a number, got {raw!r}") from None
        if math.isfinite(value):
            return value
    raise ValueError(f"{name} must be a number, got {raw!r}")


def _parse_hour(value: Any) -> datetime:
    if not isinstance(value, str):
        raise _schema(f"timestamp must be a string, got {value!r}")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise _schema(f"unparseable timestamp {value!r}") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class _SameHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate a redirect BEFORE following it (Breaker F3).

    Only https to the exact same rung host is followed; a cross-host
    or http-downgrade redirect is refused without ever fetching the
    target (no SSRF-by-redirect to internal/metadata addresses).
    """

    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old = urllib.parse.urlparse(req.full_url)
        new = urllib.parse.urlparse(newurl)
        if new.scheme != "https" or new.hostname != old.hostname \
                or new.hostname not in ALLOWED_HOSTS:
            raise ValueError(
                f"redirect refused before following: "
                f"{old.scheme}://{old.hostname} -> "
                f"{new.scheme}://{new.hostname}")
        return super().redirect_request(
            req, fp, code, msg, headers, newurl)


def _fetch_json(url: str, timeout_s: int = 15) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError(
            f"{parsed.scheme}://{parsed.hostname} is not an "
            f"observatory rung")
    req = urllib.request.Request(
        url, headers={"User-Agent": "nomorals-planetary-observatory/1"})
    opener = urllib.request.build_opener(_SameHostRedirectHandler())
    deadline = time.monotonic() + timeout_s  # total, not per-read
    chunks: list[bytes] = []
    total = 0
    with opener.open(req, timeout=timeout_s) as resp:
        while True:
            if time.monotonic() > deadline:
                raise ValueError(
                    f"rung fetch exceeded {timeout_s}s total deadline")
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > 1_000_000:
                raise ValueError("rung response exceeded 1MB cap")
            chunks.append(chunk)
    data = json.loads(b"".join(chunks).decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("rung returned non-object JSON")
    return data


def _prov(action: str, now: float, **extra: Any) -> dict[str, Any]:
    return {"organ": "planetary_observatory", "action": action,
            "source": _SOURCES[action], "retrieved_at": now,
            "retrieved_at_iso": datetime.fromtimestamp(
                now, timezone.utc).isoformat(), **extra}


def _haversine_km(lat1: float, lon1: float,
                  lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) \
        * math.sin(dl / 2) ** 2
    return 6371.0088 * 2 * math.asin(min(1.0, math.sqrt(a)))


def parse_ask(text: str) -> dict[str, Any]:
    t = " ".join((text or "").strip().split())
    if not t:
        return _bad("ask text must not be empty")
    low = t.lower()
    if low in ("observatory status", "planetary status",
               "which observatory sources are configured"):
        return {"action": "status"}
    if low in ("observatory sources", "list observatory sources"):
        return {"action": "sources"}
    coord = re.search(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", t)
    point: dict[str, Any] = {}
    if coord:
        point = {"latitude": float(coord.group(1)),
                 "longitude": float(coord.group(2))}
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", t)
    # Explicit animal/species prefix wins first, so "moon bear" and
    # "earthquake frog" are species queries, not sky/seismic (F7).
    m = re.match(r"(?:animal|species|wildlife)(?: search)?"
                 r"(?: for)?\s+(.+)", t, re.IGNORECASE)
    if m:
        return {"action": "species", "query": m.group(1).strip()}
    if re.search(r"\b(earthquakes?|seismic|quake)\b", low):
        if not point:
            place = re.search(
                r"\b(?:near|in|at|around)\s+"
                r"([A-Za-z][A-Za-z .'\-]*?)"
                r"(?:\s+(?:last|past|magnitude|mag)\b|$)", t,
                re.IGNORECASE)
            if place and place.group(1).strip().lower() not in (
                    "global", "the world", "worldwide", "everywhere"):
                return _bad(
                    f"named place {place.group(1).strip()!r} cannot "
                    f"be geocoded here and will not be silently "
                    f"ignored for a global query; give coordinates, "
                    f"e.g. 'earthquakes near 6.45, 3.39'")
        out: dict[str, Any] = {"action": "earthquakes", **point}
        m = re.search(r"(?:last|past)\s+(\d+)\s+days?", low)
        if m:
            out["days"] = int(m.group(1))
        m = re.search(r"(?:magnitude|mag)\s*(?:>=|over|above)?\s*"
                      r"(\d+(?:\.\d+)?)", low)
        if m:
            out["min_magnitude"] = float(m.group(1))
        return out
    if re.search(r"\b(air quality|aqi|pollution|pm2\.?5)\b", low):
        if not point:
            return _bad("air quality needs coordinates, e.g. "
                        "'air quality at 6.45, 3.39'")
        return {"action": "air_quality", **point}
    if re.search(r"\b(climate|temperature history|rainfall history)\b",
                 low):
        if not point or len(dates) < 2:
            return _bad("climate needs coordinates and two dates, "
                        "e.g. 'climate at 6.45, 3.39 from "
                        "2020-01-01 to 2020-12-31'")
        return {"action": "climate", **point,
                "start": dates[0], "end": dates[1]}
    if re.search(r"\b(sunrise|sunset|moon|sky|day length)\b", low):
        if not point:
            return _bad("sky needs coordinates, e.g. 'sunrise and "
                        "moon at 6.45, 3.39 on 2026-12-25'")
        return {"action": "sky", **point,
                "on": dates[0] if dates else ""}
    if re.search(r"\b(place brief|earth brief|observatory brief)\b",
                 low):
        if not point:
            return _bad("place brief needs coordinates, e.g. "
                        "'place brief at 6.45, 3.39'")
        return {"action": "place_brief", **point,
                "on": dates[0] if dates else ""}
    return _bad("could not parse plain words; try 'earthquakes near "
                "6.45, 3.39', 'air quality at 6.45, 3.39', 'animal "
                "search for red panda', 'sunrise and moon at 6.45, "
                "3.39', or 'climate at 6.45, 3.39 from 2020-01-01 "
                "to 2020-12-31'")


def _earthquakes(lat, lon, radius_km, days, min_mag, limit,
                 fetch, now):
    end = datetime.fromtimestamp(now, timezone.utc)
    start = end - timedelta(days=days)
    params = {
        "format": "geojson",
        "starttime": start.strftime("%Y-%m-%dT%H:%M:%S"),
        "endtime": end.strftime("%Y-%m-%dT%H:%M:%S"),
        "minmagnitude": min_mag, "limit": limit,
        "orderby": "time",
    }
    if lat is not None:
        params.update({"latitude": lat, "longitude": lon,
                       "maxradiuskm": radius_km})
    url = ("https://earthquake.usgs.gov/fdsnws/event/1/query?"
           + urllib.parse.urlencode(params))
    data = fetch(url)
    metadata = data.get("metadata")
    features = data.get("features")
    if not isinstance(metadata, dict) \
            or metadata.get("status") != 200 \
            or not isinstance(features, list):
        raise _schema("USGS payload needs metadata.status=200 "
                      "and features (list); empty/malformed body "
                      "is not a legitimate zero")
    # Live USGS query metadata carries no count (verified
    # 2026-12-26); the true total lives on the count endpoint.
    # Fetch it; if that rung fails, total is honestly unknown.
    total = None
    count_error = None
    count_params = {k: v for k, v in params.items()
                    if k not in ("limit", "orderby")}
    count_url = ("https://earthquake.usgs.gov/fdsnws/event/1/count?"
                 + urllib.parse.urlencode(count_params))
    try:
        count_data = fetch(count_url)
        count = count_data.get("count")
        if not isinstance(count, int) or isinstance(count, bool) \
                or count < len(features):
            raise _schema("USGS count payload malformed")
        total = count
    except Exception as exc:  # noqa: BLE001 - named, not faked
        count_error = str(exc)[:200]
    rows = []
    for feat in features:
        if not isinstance(feat, dict) \
                or not isinstance(feat.get("properties"), dict) \
                or not isinstance(feat.get("geometry"), dict):
            raise _schema("USGS feature missing properties/geometry")
        props = feat["properties"]
        coords = feat["geometry"].get("coordinates")
        if not isinstance(coords, list) or len(coords) < 2 \
                or not all(_is_num(c) for c in coords[:2]):
            raise _schema("USGS feature coordinates malformed")
        if props.get("mag") is not None and not _is_num(props["mag"]):
            raise _schema("USGS feature magnitude malformed")
        if not _is_num(props.get("time")):
            raise _schema("USGS feature time malformed")
        elon, elat = coords[0], coords[1]
        depth = coords[2] if len(coords) > 2 and _is_num(coords[2]) \
            else None
        raw_url = props.get("url")
        url_ok = isinstance(raw_url, str) and \
            urllib.parse.urlparse(raw_url).scheme == "https" and \
            urllib.parse.urlparse(raw_url).hostname == \
            "earthquake.usgs.gov"
        row = {
            "id": feat.get("id"), "magnitude": props.get("mag"),
            "place": props.get("place"),
            "time_ms": props.get("time"),
            "status": props.get("status"),
            "updated_ms": props.get("updated"),
            "tsunami": bool(props.get("tsunami")),
            "alert": props.get("alert"),
            "latitude": elat, "longitude": elon,
            "depth_km": depth,
            "url": raw_url if url_ok else None,
            "distance_km": (
                round(_haversine_km(lat, lon, elat, elon), 1)
                if lat is not None else None),
        }
        if raw_url is not None and not url_ok:
            row["url_rejected"] = "non-USGS-https URL dropped"
        row["provenance"] = _prov("earthquakes", now)
        rows.append(row)
    truncated = (total > len(rows)) if total is not None \
        else (len(rows) >= limit)
    notes = []
    if total is None:
        notes.append(f"total unknown: USGS count rung failed "
                     f"({count_error}); truncated="
                     f"{truncated} is inferred from page size "
                     f"vs limit, named not exact")
    if not rows:
        notes.append("zero events in window: the rung ran, schema "
                     "validated, and returned none, named not silent")
    if truncated:
        notes.append(f"truncated: showing {len(rows)} of {total} "
                     f"matching events (limit {limit})")
    if lat is None:
        notes.append("global query: no point given, named not "
                     "implied local")
    return {"ok": True, "action": "earthquakes",
            "point": {"latitude": lat, "longitude": lon},
            "radius_km": radius_km if lat is not None else None,
            "days": days, "min_magnitude": min_mag,
            "total": total, "returned": len(rows),
            "truncated": truncated, "limit": limit,
            "events": rows, "notes": notes,
            "provenance": _prov("earthquakes", now,
                                metadata_count=total,
                                count_rung="usgs /count endpoint")}


def _air_quality(lat, lon, fetch, now):
    params = {
        "latitude": lat, "longitude": lon,
        "current": ("european_aqi,us_aqi,pm2_5,pm10,ozone,"
                    "nitrogen_dioxide"),
        "hourly": "european_aqi,us_aqi,pm2_5",
        "forecast_days": 3, "timezone": "UTC",
    }
    url = ("https://air-quality-api.open-meteo.com/v1/air-quality?"
           + urllib.parse.urlencode(params))
    data = fetch(url)
    current = data.get("current")
    hourly = data.get("hourly")
    fields = ("european_aqi", "us_aqi", "pm2_5", "pm10", "ozone",
              "nitrogen_dioxide")
    if not isinstance(current, dict) or not isinstance(hourly, dict) \
            or not _is_num(data.get("latitude")) \
            or not _is_num(data.get("longitude")):
        raise _schema("Open-Meteo air payload needs current, hourly "
                      "and modeled-grid latitude/longitude")
    if any(f not in current for f in fields) or all(
            current[f] is None for f in fields):
        raise _schema("Open-Meteo current missing expected fields "
                      "or all-null; not legitimate calm")
    if any(current[f] is not None and not _is_num(current[f])
           for f in fields):
        raise _schema("Open-Meteo current values malformed")
    current_at = _parse_hour(current.get("time"))
    times = hourly.get("time")
    if not isinstance(times, list) or not times:
        raise _schema("Open-Meteo hourly.time missing")
    for key in ("european_aqi", "us_aqi", "pm2_5"):
        if not isinstance(hourly.get(key), list) \
                or len(hourly[key]) != len(times):
            raise _schema(f"Open-Meteo hourly.{key} length does "
                          f"not match hourly.time")
    parsed_times = [_parse_hour(t) for t in times]
    hour_floor = current_at.replace(minute=0, second=0,
                                    microsecond=0)
    try:
        start_idx = parsed_times.index(hour_floor)
    except ValueError:
        raise _schema("current.time hour not present in hourly.time; "
                      "next-24h window cannot be anchored") from None
    window = list(range(start_idx,
                        min(start_idx + 24, len(times))))
    peaks: dict[str, Any] = {}
    coverage: dict[str, Any] = {}
    for key in ("european_aqi", "us_aqi", "pm2_5"):
        vals = [hourly[key][i] for i in window
                if _is_num(hourly[key][i])]
        peaks[key] = max(vals) if vals else None
        coverage[key] = {"hours_with_data": len(vals),
                         "of_hours": 24,
                         "coverage": f"{len(vals)}/24"}
    age_hours = round((now - current_at.timestamp()) / 3600, 2)
    notes = []
    if age_hours > 3:
        notes.append(f"stale current: current.time is {age_hours}h "
                     f"old, named not presented as fresh")
    if age_hours < -1:
        notes.append(f"current.time is {-age_hours}h in the future "
                     f"vs retrieved_at, named")
    if len(window) < 24:
        notes.append(f"hourly window truncated: {len(window)}/24 "
                     f"hours available from current hour")
    return {"ok": True, "action": "air_quality",
            "point": {"latitude": lat, "longitude": lon},
            "modeled_point": {
                "latitude": data["latitude"],
                "longitude": data["longitude"],
                "elevation_m": data.get("elevation"),
                "note": "Open-Meteo modeled grid cell, not the "
                        "exact requested point"},
            "current": current,
            "current_units": data.get("current_units") or {},
            "current_age_hours": age_hours,
            "next_24h_peak": peaks,
            "next_24h_coverage": coverage,
            "next_24h_window": {
                "start": times[window[0]],
                "end": times[window[-1]],
                "anchored_at": "current.time hour"},
            "notes": notes,
            "provenance": _prov("air_quality", now)}


def _climate_period(lat, lon, start: date, end: date, fetch):
    params = {
        "latitude": lat, "longitude": lon,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "daily": ("temperature_2m_mean,temperature_2m_max,"
                  "temperature_2m_min,precipitation_sum"),
        "timezone": "UTC",
    }
    url = ("https://archive-api.open-meteo.com/v1/archive?"
           + urllib.parse.urlencode(params))
    data = fetch(url)
    daily = data.get("daily")
    expected = [(start + timedelta(days=i)).isoformat()
                for i in range((end - start).days + 1)]
    if not isinstance(daily, dict) \
            or daily.get("time") != expected:
        raise _schema(
            f"ERA5 daily.time must cover exactly "
            f"{expected[0]}..{expected[-1]} ({len(expected)} days); "
            f"a short/empty body is not a legitimate aggregate")
    variables = ("temperature_2m_mean", "temperature_2m_max",
                 "temperature_2m_min", "precipitation_sum")
    for key in variables:
        if not isinstance(daily.get(key), list) \
                or len(daily[key]) != len(expected) or any(
                    v is not None and not _is_num(v)
                    for v in daily[key]):
            raise _schema(f"ERA5 daily.{key} malformed or length "
                          f"mismatch vs daily.time")

    def agg(key: str) -> dict[str, Any]:
        vals = [v for v in daily[key] if _is_num(v)]
        base = {"days": len(vals), "expected_days": len(expected),
                "coverage": round(len(vals) / len(expected), 4)}
        if not vals:
            return {**base, "mean": None, "min": None,
                    "max": None, "sum": None}
        return {**base,
                "mean": round(sum(vals) / len(vals), 3),
                "min": min(vals), "max": max(vals),
                "sum": round(sum(vals), 3)}

    period = {
        "start": start.isoformat(), "end": end.isoformat(),
        "expected_days": len(expected),
        "temperature_mean_c": agg("temperature_2m_mean"),
        "temperature_max_c": agg("temperature_2m_max"),
        "temperature_min_c": agg("temperature_2m_min"),
        "precipitation_mm": agg("precipitation_sum"),
    }
    if all(period[k]["days"] == 0 for k in
           ("temperature_mean_c", "temperature_max_c",
            "temperature_min_c", "precipitation_mm")):
        raise _schema("ERA5 returned all-null daily values for the "
                      "period; not a legitimate aggregate")
    if _is_num(data.get("latitude")) and _is_num(data.get("longitude")):
        period["modeled_point"] = {
            "latitude": data["latitude"],
            "longitude": data["longitude"],
            "elevation_m": data.get("elevation"),
            "note": "ERA5 modeled grid cell, not the exact "
                    "requested point"}
    return period


def _climate(lat, lon, start, end, base_start, base_end, fetch, now):
    period = _climate_period(lat, lon, start, end, fetch)
    notes = []
    for key in ("temperature_mean_c", "precipitation_mm"):
        if period[key]["coverage"] < 1:
            notes.append(
                f"{key} coverage {period[key]['days']}/"
                f"{period[key]['expected_days']} days")
    out: dict[str, Any] = {
        "ok": True, "action": "climate",
        "point": {"latitude": lat, "longitude": lon},
        "period": period, "notes": notes,
        "provenance": _prov(
            "climate", now,
            note="ERA5 reanalysis archive, not a station reading; "
                 "recent days may lag the archive"),
    }
    if base_start is not None:
        baseline = _climate_period(lat, lon, base_start, base_end,
                                   fetch)
        out["baseline"] = baseline
        delta: dict[str, Any] = {}
        delta_notes = []
        for key in ("temperature_mean_c", "precipitation_mm"):
            a, b = period[key], baseline[key]
            if a["coverage"] < COVERAGE_MIN \
                    or b["coverage"] < COVERAGE_MIN:
                delta[key + "_mean"] = None
                delta_notes.append(
                    f"{key} delta refused: coverage period "
                    f"{a['days']}/{a['expected_days']} vs baseline "
                    f"{b['days']}/{b['expected_days']} below "
                    f"{COVERAGE_MIN:.0%} threshold, named not "
                    f"presented as comparable")
            elif a["mean"] is None or b["mean"] is None:
                delta[key + "_mean"] = None
                delta_notes.append(f"{key} delta unavailable: "
                                   f"null mean on one side")
            else:
                delta[key + "_mean"] = round(a["mean"] - b["mean"], 3)
        out["delta_vs_baseline"] = delta
        out["delta_notes"] = delta_notes
    return out


def _species(query, limit, offset, fetch, now):
    # GBIF relevance puts host-named viruses first for common
    # names ("red panda" -> partitivirus); fetch ONE candidate
    # window from raw offset 0, rerank it, then page inside the
    # reranked window so pages partition (Breaker F4). Paging
    # beyond the window is refused by the dispatcher, named.
    params = {"q": query, "limit": CANDIDATE_WINDOW, "offset": 0}
    url = ("https://api.gbif.org/v1/species/search?"
           + urllib.parse.urlencode(params))
    data = fetch(url)
    count = data.get("count")
    results = data.get("results")
    if not isinstance(count, int) or isinstance(count, bool) \
            or count < 0 or not isinstance(results, list) \
            or count < len(results):
        raise _schema("GBIF payload needs count (int >= results) "
                      "and results (list); empty/malformed body "
                      "is not a legitimate zero")
    rows = []
    for item in results:
        if not isinstance(item, dict) \
                or not isinstance(item.get("scientificName"), str):
            raise _schema("GBIF result missing scientificName")
        row = {
            "key": item.get("key"),
            "dataset_key": item.get("datasetKey"),
            "scientific_name": item.get("scientificName"),
            "canonical_name": item.get("canonicalName"),
            "vernacular_names": [
                v.get("vernacularName")
                for v in (item.get("vernacularNames") or [])[:5]
                if isinstance(v, dict)],
            "rank": item.get("rank"),
            "status": item.get("taxonomicStatus"),
            "kingdom": item.get("kingdom"),
            "phylum": item.get("phylum"),
            "class": item.get("class"),
            "order": item.get("order"),
            "family": item.get("family"),
            "genus": item.get("genus"),
            "species": item.get("species"),
            "num_occurrences": item.get("numOccurrences"),
        }
        row["provenance"] = _prov("species", now)
        rows.append(row)
    q = query.lower()
    def rank_key(row):
        vern = [v.lower() for v in row["vernacular_names"] if v]
        exact = q in vern or q == (row["canonical_name"] or "").lower()
        contains = any(q in v for v in vern)
        rank_order = {"SPECIES": 0, "SUBSPECIES": 1, "GENUS": 2,
                      "FAMILY": 3}.get(row["rank"], 4)
        return (0 if exact else 1 if contains else 2, rank_order,
                -(row["num_occurrences"] or 0))
    rows.sort(key=rank_key)
    page = rows[offset:offset + limit]
    notes = []
    if not rows:
        notes.append("zero species matched: GBIF ran, schema "
                     "validated, and returned none, named not silent")
    elif not page:
        notes.append(f"offset {offset} beyond reranked window of "
                     f"{len(rows)}; empty page named")
    if count > len(rows):
        notes.append(
            f"reranked candidate window is the first "
            f"{CANDIDATE_WINDOW} raw GBIF hits of {count} total; "
            f"paging partitions this window only")
    return {"ok": True, "action": "species", "query": query,
            "candidate_window": CANDIDATE_WINDOW,
            "window_total": len(rows),
            "ranking": "exact vernacular/canonical, then "
                       "vernacular contains, then occurrences; "
                       "offset/limit page the reranked window",
            "total": count, "limit": limit,
            "offset": offset, "results": page,
            "notes": notes,
            "provenance": _prov("species", now)}


def _sky(lat, lon, on: date, now):
    # NOAA-style solar approximation; labelled, not ephemeris-grade.
    n = on.timetuple().tm_yday
    decl = math.radians(-23.44 * math.cos(
        math.radians(360 / 365 * (n + 10))))
    lat_r = math.radians(lat)
    cos_h = -math.tan(lat_r) * math.tan(decl)
    polar = None
    if cos_h < -1:
        polar, day_hours = "polar_day", 24.0
        sunrise = sunset = None
    elif cos_h > 1:
        polar, day_hours = "polar_night", 0.0
        sunrise = sunset = None
    else:
        half_day = math.degrees(math.acos(cos_h)) / 15.0
        day_hours = round(2 * half_day, 3)
        solar_noon_utc = 12.0 - lon / 15.0
        def fmt(hours: float) -> str:
            mins = int(round((hours % 24) * 60)) % (24 * 60)
            return f"{mins // 60:02d}:{mins % 60:02d} UTC"
        sunrise = fmt(solar_noon_utc - half_day)
        sunset = fmt(solar_noon_utc + half_day)
    # Moon age from a known new moon epoch (2000-01-06 18:14 UTC).
    epoch = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)
    moment = datetime(on.year, on.month, on.day, 12,
                      tzinfo=timezone.utc)
    age = ((moment - epoch).total_seconds() / 86400.0) % 29.530588853
    illum = round((1 - math.cos(2 * math.pi * age / 29.530588853))
                  / 2, 4)
    phase = ("new" if age < 1.85 or age > 27.68 else
             "waxing_crescent" if age < 5.54 else
             "first_quarter" if age < 9.23 else
             "waxing_gibbous" if age < 12.92 else
             "full" if age < 16.61 else
             "waning_gibbous" if age < 20.30 else
             "last_quarter" if age < 23.99 else "waning_crescent")
    return {"ok": True, "action": "sky",
            "point": {"latitude": lat, "longitude": lon},
            "date": on.isoformat(),
            "sunrise_utc": sunrise, "sunset_utc": sunset,
            "day_length_hours": day_hours, "polar": polar,
            "solar_declination_deg": round(math.degrees(decl), 3),
            "moon": {"age_days": round(age, 3), "phase": phase,
                     "illumination": illum},
            "provenance": _prov(
                "sky", now,
                note="deterministic approximation (NOAA-style "
                     "solar geometry + synodic moon age); "
                     "minutes-level, not ephemeris-grade")}


def planetary_observatory(
    action: str = "status", query: str = "", text: str = "",
    latitude: Any = None, longitude: Any = None,
    radius_km: Any = 500, days: Any = 7,
    min_magnitude: Any = 2.5, limit: Any = 20, offset: Any = 0,
    start: str = "", end: str = "",
    baseline_start: str = "", baseline_end: str = "",
    on: str = "",
    *, _fetch: Callable[[str], dict[str, Any]] | None = None,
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
        min_magnitude = parsed.get("min_magnitude", min_magnitude)
        query = parsed.get("query", query)
        start = parsed.get("start", start)
        end = parsed.get("end", end)
        on = parsed.get("on", on)
    now = _now()
    fetch = _fetch or _fetch_json
    if action == "status":
        return {"ok": True, "action": "status",
                "sources": _SOURCES, "actions": list(ACTIONS),
                "caps": {"limit": MAX_LIMIT, "query_chars": MAX_QUERY,
                         "radius_km": "1..2000", "days": "1..30",
                         "climate_days": "<=366 per period"},
                "provenance": _prov("status", now,
                                    network="none claimed")}
    if action == "sources":
        return {"ok": True, "action": "sources",
                "sources": _SOURCES,
                "allowed_hosts": sorted(ALLOWED_HOSTS),
                "provenance": _prov("sources", now,
                                    network="none claimed")}
    limit = _int("limit", limit, 1, MAX_LIMIT)
    if isinstance(limit, dict):
        return limit
    offset = _int("offset", offset, 0, 500)
    if isinstance(offset, dict):
        return offset
    try:
        if action == "earthquakes":
            point = _point(latitude, longitude, required=False)
            if isinstance(point, dict):
                return point
            radius = _num("radius_km", radius_km, 1, 2000)
            if isinstance(radius, dict):
                return radius
            days_v = _int("days", days, 1, 30)
            if isinstance(days_v, dict):
                return days_v
            mag = _num("min_magnitude", min_magnitude, -1, 10)
            if isinstance(mag, dict):
                return mag
            return _earthquakes(point[0], point[1], radius, days_v,
                                mag, limit, fetch, now)
        if action == "species":
            if not isinstance(query, str) or not query.strip():
                return _bad("query must be a non-empty string")
            if len(query.strip()) > MAX_QUERY:
                return _bad(f"query must be <= {MAX_QUERY} chars")
            if offset + limit > CANDIDATE_WINDOW:
                return _bad(
                    f"species offset+limit must be <= "
                    f"{CANDIDATE_WINDOW} (reranked candidate "
                    f"window), got offset={offset} limit={limit}; "
                    f"refused named, never clamped")
            return _species(query.strip(), limit, offset, fetch, now)
        point = _point(latitude, longitude, required=True)
        if isinstance(point, dict):
            return point
        lat, lon = point
        if action == "air_quality":
            return _air_quality(lat, lon, fetch, now)
        if action == "sky":
            on_d = _date("on", on) if on else \
                datetime.fromtimestamp(now, timezone.utc).date()
            if isinstance(on_d, dict):
                return on_d
            return _sky(lat, lon, on_d, now)
        if action == "climate":
            start_d, end_d = _date("start", start), _date("end", end)
            for v in (start_d, end_d):
                if isinstance(v, dict):
                    return v
            today = datetime.fromtimestamp(now, timezone.utc).date()
            for name, value in (("start", start_d), ("end", end_d)):
                if value < ERA5_START:
                    return _bad(f"climate {name} {value} precedes "
                                f"ERA5 archive floor {ERA5_START}")
                if value > today:
                    return _bad(f"climate {name} {value} is in the "
                                f"future (today {today}); ERA5 "
                                f"archive cannot answer it")
            if end_d < start_d:
                return _bad("end must not precede start")
            if (end_d - start_d).days > 365:
                return _bad("climate period must be <= 366 days")
            base_s = base_e = None
            if baseline_start or baseline_end:
                base_s = _date("baseline_start", baseline_start)
                base_e = _date("baseline_end", baseline_end)
                for v in (base_s, base_e):
                    if isinstance(v, dict):
                        return v
                if base_s < ERA5_START or base_e > today:
                    return _bad(f"baseline must lie within ERA5 "
                                f"archive {ERA5_START}..{today}")
                if base_e < base_s or (base_e - base_s).days > 365:
                    return _bad("baseline must be a <= 366-day "
                                "period ending after it starts")
            return _climate(lat, lon, start_d, end_d,
                            base_s, base_e, fetch, now)
        if action == "place_brief":
            on_d = _date("on", on) if on else \
                datetime.fromtimestamp(now, timezone.utc).date()
            if isinstance(on_d, dict):
                return on_d
            radius = _num("radius_km", radius_km, 1, 2000)
            if isinstance(radius, dict):
                return radius
            days_v = _int("days", days, 1, 30)
            if isinstance(days_v, dict):
                return days_v
            mag = _num("min_magnitude", min_magnitude, -1, 10)
            if isinstance(mag, dict):
                return mag
            brief: dict[str, Any] = {
                "ok": True, "action": "place_brief",
                "point": {"latitude": lat, "longitude": lon},
                "sky": _sky(lat, lon, on_d, now),
                "rungs_failed": {},
            }
            for name, fn in (
                    ("earthquakes",
                     lambda: _earthquakes(lat, lon, radius, days_v,
                                          mag, limit, fetch, now)),
                    ("air_quality",
                     lambda: _air_quality(lat, lon, fetch, now))):
                try:
                    brief[name] = fn()
                except Exception as exc:  # noqa: BLE001
                    brief["rungs_failed"][name] = str(exc)[:300]
            brief["partial"] = bool(brief["rungs_failed"])
            brief["provenance"] = _prov(
                "place_brief", now,
                composed=["earthquakes", "air_quality", "sky"],
                rungs_failed=sorted(brief["rungs_failed"]))
            return brief
    except Exception as exc:  # noqa: BLE001 - rung named, not faked
        return _rung(f"{action} rung failed: {exc}")
    return _bad(f"unhandled action {action!r}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "planetary_observatory",
        description=(
            "Earth-systems observatory: earthquakes (USGS), air "
            "quality + climate archive (Open-Meteo), species/"
            "animal taxonomy (GBIF), local sun/moon, composed "
            "place briefs, provenance on every row, rung-down "
            "named. Plain words: 'earthquakes near 6.45, 3.39', "
            "'air quality at 6.45, 3.39', 'animal search for red "
            "panda'. Actions: status|sources|earthquakes|"
            "air_quality|climate|species|sky|place_brief|ask."),
        capability=Capability.NET_OUT,
        action_capabilities={
            "status": Capability.MEM_READ,
            "sources": Capability.MEM_READ,
            "earthquakes": Capability.NET_OUT,
            "air_quality": Capability.NET_OUT,
            "climate": Capability.NET_OUT,
            "species": Capability.NET_OUT,
            "sky": Capability.MEM_READ,
            "place_brief": Capability.NET_OUT,
            "ask": Capability.NET_OUT,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["geo.point", "text.query", "time.range"],
            "outputs": ["earth.events", "earth.air",
                        "earth.climate", "earth.species",
                        "earth.sky"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|sources|earthquakes|"
                      "air_quality|climate|species|sky|"
                      "place_brief|ask",
            "query": "str — species/animal query (<=200 chars)",
            "text": "str — plain words for ask",
            "latitude": "float — -90..90",
            "longitude": "float — -180..180",
            "radius_km": "float — earthquake radius 1..2000",
            "days": "int — earthquake window 1..30",
            "min_magnitude": "float — -1..10",
            "limit": "int — page size 1..50",
            "offset": "int — species offset within reranked "
                      "100-candidate window (offset+limit<=100)",
            "start": "str — climate start YYYY-MM-DD",
            "end": "str — climate end YYYY-MM-DD",
            "baseline_start": "str — optional baseline start",
            "baseline_end": "str — optional baseline end",
            "on": "str — sky date YYYY-MM-DD",
        },
        examples=["earthquakes near 6.45, 3.39",
                  "air quality at 6.45, 3.39",
                  "animal search for red panda",
                  "sunrise and moon at 6.45, 3.39"],
    )
    def planetary_observatory_tool(
            action: str = "status", query: str = "",
            text: str = "", latitude: Any = None,
            longitude: Any = None, radius_km: Any = 500,
            days: Any = 7, min_magnitude: Any = 2.5,
            limit: Any = 20, offset: Any = 0, start: str = "",
            end: str = "", baseline_start: str = "",
            baseline_end: str = "",
            on: str = "") -> dict[str, Any]:
        return planetary_observatory(
            action=action, query=query, text=text,
            latitude=latitude, longitude=longitude,
            radius_km=radius_km, days=days,
            min_magnitude=min_magnitude, limit=limit,
            offset=offset, start=start, end=end,
            baseline_start=baseline_start,
            baseline_end=baseline_end, on=on)
