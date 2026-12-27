"""Ocean, tides, ephemeris and food: the sea-sky-kitchen department.

The planetary observatory (PR55) gave Devon Earth-systems; the tree
still had no ocean/tide surface, no ephemeris deeper than a sunrise
approximation, and no food/recipe/nutrition organ at all (pakidev
``recipe`` sat in the unclaimed missing-33). This organ is that
department, composed from keyless public rungs plus local astronomy,
provenance on every row, rung-down named, never invented:

- ``status`` / ``sources`` — rung vocabulary, caps, no network.
- ``ocean`` — Open-Meteo marine: current wave/swell/wind-wave
  height, direction, period, sea-surface temperature, plus the
  next-24h peak wave height from the hourly series.
- ``tides`` — NOAA CO-OPS station tide predictions (high/low) for
  a window plus the latest observed water level; next high/low
  derived against now. Station-scoped: NOAA has no global tide
  grid, and this organ says so instead of faking one.
- ``ephemeris`` — local computed astronomy deeper than sunrise:
  solar position (azimuth/elevation) at an instant, sunrise,
  sunset, solar noon, civil/nautical/astronomical twilight bounds,
  day length, solar declination and equation of time, sidereal
  time, moon age/phase/illumination, ecliptic longitudes, and the
  next new/full moon estimate. Labelled computed approximation.
- ``recipe`` — TheMealDB search by name or main ingredient, or
  lookup by id: ingredients with measures, category/area, source
  and video links, instructions. Closes the pakidev ``recipe``
  floor and exceeds it via composition below.
- ``nutrition`` — Open Food Facts search or barcode: per-100g
  nutriments, Nutri-Score, NOVA group, allergens where declared.
- ``meal_plan`` — composition: pick recipes (ids or a search),
  scale ingredient quantities by a serving factor with real
  fraction arithmetic, aggregate a shopping list across recipes.
  Unparseable measures are carried verbatim and named, never
  silently dropped or guessed.
- ``coastal_brief`` — ocean + ephemeris (+ tides when a station
  is given) composed for one point; failed rungs named.
- ``ask`` — plain words: "waves at 6.45, 3.39", "tides at station
  9414290", "ephemeris at 6.45, 3.39 on 2026-12-26", "recipe for
  chicken curry", "recipes with chicken_breast", "nutrition for
  jollof", "barcode 3017620422003".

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
from fractions import Fraction
from typing import Any, Callable

__all__ = ["ocean_food", "parse_ask", "register", "ACTIONS",
           "scale_measure"]

ACTIONS = ("status", "sources", "ocean", "tides", "ephemeris",
           "recipe", "nutrition", "meal_plan", "coastal_brief",
           "ask")
MAX_LIMIT = 25
MAX_QUERY = 200
MAX_RECIPES = 8
ALLOWED_HOSTS = frozenset({
    "marine-api.open-meteo.com",
    "api.tidesandcurrents.noaa.gov",
    "www.themealdb.com",
    "world.openfoodfacts.org",
    "search.openfoodfacts.org",
})
_SOURCES = {
    "ocean": "Open-Meteo marine API (keyless)",
    "tides": "NOAA CO-OPS tidesandcurrents API (keyless)",
    "ephemeris": "local computed solar/lunar ephemeris",
    "recipe": "TheMealDB API (keyless public tier)",
    "nutrition": "Open Food Facts API (keyless, ODbL)",
    "meal_plan": "local composition over TheMealDB recipes",
    "coastal_brief": "local composition over ocean/tides/ephemeris",
}
_SYNODIC = 29.530588853
_KNOWN_NEW_MOON = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)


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


def _fetch_json(url: str, timeout_s: int = 15) -> dict[str, Any]:
    host = urllib.parse.urlparse(url).hostname or ""
    if host not in ALLOWED_HOSTS:
        raise ValueError(f"host {host!r} is not an ocean/food rung")
    req = urllib.request.Request(
        url, headers={"User-Agent": "nomorals-ocean-food/1"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        final_host = urllib.parse.urlparse(resp.geturl()).hostname or ""
        if final_host not in ALLOWED_HOSTS:
            raise ValueError(f"redirect to non-rung host {final_host!r}")
        raw = resp.read(1_000_001)
    if len(raw) > 1_000_000:
        raise ValueError("rung response exceeded 1MB cap")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("rung returned non-object JSON")
    return data


def _prov(action: str, now: float, **extra: Any) -> dict[str, Any]:
    return {"organ": "ocean_food", "action": action,
            "source": _SOURCES[action], "retrieved_at": now, **extra}


def parse_ask(text: str) -> dict[str, Any]:
    t = " ".join((text or "").strip().split())
    if not t:
        return _bad("ask text must not be empty")
    low = t.lower()
    if low in ("ocean food status", "sea sky kitchen status"):
        return {"action": "status"}
    if low in ("ocean food sources", "list ocean food sources"):
        return {"action": "sources"}
    coord = re.search(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", t)
    point: dict[str, Any] = {}
    if coord:
        point = {"latitude": float(coord.group(1)),
                 "longitude": float(coord.group(2))}
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", t)
    station = re.search(r"station\s+(\d{6,8})", low)
    if re.search(r"\b(tides?|high tide|low tide)\b", low):
        out: dict[str, Any] = {"action": "tides", **point}
        if station:
            out["station"] = station.group(1)
        m = re.search(r"(?:next|for)\s+(\d+)\s+days?", low)
        if m:
            out["days"] = int(m.group(1))
        return out
    if re.search(r"\b(waves?|ocean|sea state|swell|sea temperature)\b",
                 low):
        return {"action": "ocean", **point}
    if re.search(r"\b(ephemeris|sunrise|sunset|twilight|moon phase|"
                 r"solar noon|sidereal)\b", low):
        out = {"action": "ephemeris", **point}
        if dates:
            out["on"] = dates[0]
        return out
    if re.search(r"\b(coastal brief|coast brief)\b", low):
        out = {"action": "coastal_brief", **point}
        if station:
            out["station"] = station.group(1)
        if dates:
            out["on"] = dates[0]
        return out
    m = re.search(r"barcode\s+(\d{8,14})", low)
    if m:
        return {"action": "nutrition", "barcode": m.group(1)}
    m = re.search(r"nutrition(?:\s+facts?)?\s+for\s+(.+)$", low)
    if m:
        return {"action": "nutrition", "query": m.group(1).strip()}
    m = re.search(r"recipes?\s+with\s+(.+)$", low)
    if m:
        return {"action": "recipe",
                "ingredient": m.group(1).strip().replace(" ", "_")}
    m = re.search(r"recipes?\s+for\s+(.+)$", low)
    if m:
        return {"action": "recipe", "query": m.group(1).strip()}
    m = re.search(r"meal plan\s+(?:for\s+)?(.+)$", low)
    if m:
        return {"action": "meal_plan", "query": m.group(1).strip()}
    return _bad("could not parse ask; try 'waves at 6.45, 3.39', "
                "'tides at station 9414290', 'recipe for chicken "
                "curry', 'nutrition for jollof'")


def _ocean(lat: float, lon: float, fetch: Callable, now: float) -> dict:
    qs = urllib.parse.urlencode({
        "latitude": lat, "longitude": lon,
        "current": "wave_height,wave_direction,wave_period,"
                   "wind_wave_height,wind_wave_direction,"
                   "wind_wave_period,swell_wave_height,"
                   "swell_wave_direction,swell_wave_period,"
                   "sea_surface_temperature",
        "hourly": "wave_height,swell_wave_height",
        "forecast_days": 2, "timezone": "GMT"})
    data = fetch(f"https://marine-api.open-meteo.com/v1/marine?{qs}")
    cur = data.get("current") or {}
    if not cur:
        raise ValueError("marine rung returned no current block "
                         "(point may be inland)")
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    waves = hourly.get("wave_height") or []
    peak = None
    for tm, wv in list(zip(times, waves))[:24]:
        if isinstance(wv, (int, float)) and (
                peak is None or wv > peak["wave_height_m"]):
            peak = {"time_utc": tm, "wave_height_m": wv}
    return {
        "ok": True, "action": "ocean",
        "point": {"latitude": lat, "longitude": lon},
        "grid": {"latitude": data.get("latitude"),
                 "longitude": data.get("longitude")},
        "current": {
            "time_utc": cur.get("time"),
            "wave_height_m": cur.get("wave_height"),
            "wave_direction_deg": cur.get("wave_direction"),
            "wave_period_s": cur.get("wave_period"),
            "wind_wave_height_m": cur.get("wind_wave_height"),
            "wind_wave_direction_deg":
                cur.get("wind_wave_direction"),
            "wind_wave_period_s": cur.get("wind_wave_period"),
            "swell_height_m": cur.get("swell_wave_height"),
            "swell_direction_deg": cur.get("swell_wave_direction"),
            "swell_period_s": cur.get("swell_wave_period"),
            "sea_surface_temperature_c":
                cur.get("sea_surface_temperature"),
        },
        "next_24h_peak_wave": peak,
        "provenance": _prov("ocean", now),
    }


def _tides(station: str, days: int, fetch: Callable,
           now: float) -> dict:
    start = datetime.fromtimestamp(now, timezone.utc).date()
    end = start + timedelta(days=days - 1)
    base = "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter"
    qs = urllib.parse.urlencode({
        "product": "predictions", "application": "nomorals",
        "begin_date": start.strftime("%Y%m%d"),
        "end_date": end.strftime("%Y%m%d"), "datum": "MLLW",
        "station": station, "time_zone": "gmt", "units": "metric",
        "interval": "hilo", "format": "json"})
    data = fetch(f"{base}?{qs}")
    if data.get("error"):
        raise ValueError(f"NOAA predictions error: "
                         f"{str(data['error'])[:200]}")
    preds = []
    for row in data.get("predictions") or []:
        preds.append({"time_utc": row.get("t"),
                      "height_m": _to_float(row.get("v")),
                      "kind": {"H": "high", "L": "low"}.get(
                          row.get("type"), row.get("type"))})
    if not preds:
        raise ValueError("NOAA returned no predictions for station "
                         f"{station} (unknown or non-tide station)")
    now_dt = datetime.fromtimestamp(now, timezone.utc)
    nxt = {}
    for p in preds:
        try:
            t = datetime.strptime(p["time_utc"], "%Y-%m-%d %H:%M") \
                .replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            continue
        if t >= now_dt and p["kind"] not in nxt:
            nxt[p["kind"]] = p
    latest = None
    try:
        qs2 = urllib.parse.urlencode({
            "product": "water_level", "application": "nomorals",
            "date": "latest", "datum": "MLLW", "station": station,
            "time_zone": "gmt", "units": "metric", "format": "json"})
        obs = fetch(f"{base}?{qs2}")
        rows = obs.get("data") or []
        if rows:
            latest = {"time_utc": rows[0].get("t"),
                      "height_m": _to_float(rows[0].get("v")),
                      "station_name":
                          (obs.get("metadata") or {}).get("name")}
    except Exception as exc:  # noqa: BLE001 - named, not faked
        latest = {"error": str(exc)[:200]}
    return {
        "ok": True, "action": "tides", "station": station,
        "datum": "MLLW", "units": "metric",
        "window": {"start": str(start), "end": str(end),
                   "days": days},
        "predictions": preds,
        "next_high": nxt.get("high"), "next_low": nxt.get("low"),
        "latest_observed": latest,
        "note": "NOAA CO-OPS is station-scoped (US coasts); no "
                "global tide grid is claimed",
        "provenance": _prov("tides", now),
    }


def _to_float(v: Any) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _julian_day(dt: datetime) -> float:
    return dt.timestamp() / 86400.0 + 2440587.5


def _sun_coords(jd: float) -> tuple[float, float, float]:
    """Ecliptic longitude, declination, equation of time (minutes)."""
    n = jd - 2451545.0
    mean_lon = (280.460 + 0.9856474 * n) % 360.0
    anomaly = math.radians((357.528 + 0.9856003 * n) % 360.0)
    ecliptic = (mean_lon + 1.915 * math.sin(anomaly)
                + 0.020 * math.sin(2 * anomaly)) % 360.0
    obliquity = math.radians(23.439 - 0.0000004 * n)
    decl = math.asin(math.sin(obliquity)
                     * math.sin(math.radians(ecliptic)))
    ra = math.degrees(math.atan2(
        math.cos(obliquity) * math.sin(math.radians(ecliptic)),
        math.cos(math.radians(ecliptic)))) % 360.0
    eq_time = 4.0 * ((mean_lon - ra + 540.0) % 360.0 - 180.0)
    return ecliptic, decl, eq_time


def _moon_state(dt: datetime) -> dict[str, Any]:
    age = ((dt - _KNOWN_NEW_MOON).total_seconds() / 86400.0) % _SYNODIC
    frac = age / _SYNODIC
    illum = round((1 - math.cos(2 * math.pi * frac)) / 2, 4)
    names = ["new", "waxing crescent", "first quarter",
             "waxing gibbous", "full", "waning gibbous",
             "last quarter", "waning crescent"]
    phase = names[int((frac * 8) + 0.5) % 8]
    jd = _julian_day(dt)
    n = jd - 2451545.0
    moon_lon = (218.316 + 13.176396 * n) % 360.0
    to_new = (_SYNODIC - age) % _SYNODIC
    to_full = (_SYNODIC / 2 - age) % _SYNODIC
    return {
        "age_days": round(age, 3), "phase": phase,
        "illumination": illum,
        "ecliptic_longitude_deg": round(moon_lon, 3),
        "next_new_moon_utc": (dt + timedelta(days=to_new))
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "next_full_moon_utc": (dt + timedelta(days=to_full))
            .strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _event_time(lat: float, lon: float, on: date, zenith_deg: float,
                rising: bool) -> str | None:
    """UTC HH:MM:SS of sun crossing zenith, None if it never does."""
    jd = _julian_day(datetime(on.year, on.month, on.day, 12,
                               tzinfo=timezone.utc))
    _, decl, eq_time = _sun_coords(jd)
    lat_r = math.radians(lat)
    cos_h = (math.cos(math.radians(zenith_deg))
             - math.sin(lat_r) * math.sin(decl)) / (
                 math.cos(lat_r) * math.cos(decl))
    if not -1.0 <= cos_h <= 1.0:
        return None
    hour_angle = math.degrees(math.acos(cos_h))
    noon_min = 720.0 - 4.0 * lon - eq_time
    minutes = noon_min - 4.0 * hour_angle if rising \
        else noon_min + 4.0 * hour_angle
    minutes %= 1440.0
    h, rem = divmod(int(round(minutes * 60)), 3600)
    m, s = divmod(rem, 60)
    return f"{h % 24:02d}:{m:02d}:{s:02d}"


def _ephemeris(lat: float, lon: float, on: date,
               now: float) -> dict[str, Any]:
    noon_dt = datetime(on.year, on.month, on.day, 12,
                       tzinfo=timezone.utc)
    jd = _julian_day(noon_dt)
    ecliptic, decl, eq_time = _sun_coords(jd)
    # Solar position at the requested instant (now, or noon of `on`
    # when `on` is not today — named in the output either way).
    today = datetime.fromtimestamp(now, timezone.utc).date()
    instant = datetime.fromtimestamp(now, timezone.utc) \
        if on == today else noon_dt
    jd_i = _julian_day(instant)
    _, decl_i, eq_i = _sun_coords(jd_i)
    utc_min = instant.hour * 60 + instant.minute \
        + instant.second / 60.0
    true_solar_min = (utc_min + eq_i + 4.0 * lon) % 1440.0
    hour_angle = math.radians(true_solar_min / 4.0 - 180.0)
    lat_r = math.radians(lat)
    cos_zenith = (math.sin(lat_r) * math.sin(decl_i)
                  + math.cos(lat_r) * math.cos(decl_i)
                  * math.cos(hour_angle))
    zenith = math.acos(max(-1.0, min(1.0, cos_zenith)))
    elevation = 90.0 - math.degrees(zenith)
    azimuth = (math.degrees(math.atan2(
        math.sin(hour_angle),
        math.cos(hour_angle) * math.sin(lat_r)
        - math.tan(decl_i) * math.cos(lat_r))) + 180.0) % 360.0
    gmst_hours = (18.697374558 + 24.06570982441908
                  * (jd_i - 2451545.0)) % 24.0
    sunrise = _event_time(lat, lon, on, 90.833, True)
    sunset = _event_time(lat, lon, on, 90.833, False)
    day_length = None
    if sunrise and sunset:
        def _secs(t: str) -> int:
            h, m, s = (int(x) for x in t.split(":"))
            return h * 3600 + m * 60 + s
        day_length = (_secs(sunset) - _secs(sunrise)) % 86400
    return {
        "ok": True, "action": "ephemeris",
        "point": {"latitude": lat, "longitude": lon},
        "date": str(on), "times_are": "UTC",
        "sunrise_utc": sunrise, "sunset_utc": sunset,
        "solar_noon_utc": _event_time(lat, lon, on, 90.833, True)
            and _noon(lat, lon, on),
        "day_length_seconds": day_length,
        "twilight": {
            "civil_begin_utc": _event_time(lat, lon, on, 96.0, True),
            "civil_end_utc": _event_time(lat, lon, on, 96.0, False),
            "nautical_begin_utc":
                _event_time(lat, lon, on, 102.0, True),
            "nautical_end_utc":
                _event_time(lat, lon, on, 102.0, False),
            "astronomical_begin_utc":
                _event_time(lat, lon, on, 108.0, True),
            "astronomical_end_utc":
                _event_time(lat, lon, on, 108.0, False),
        },
        "polar_note": None if sunrise else
            "sun does not cross the horizon zenith on this date "
            "at this latitude (polar day/night)",
        "solar_position": {
            "instant_utc": instant.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "azimuth_deg": round(azimuth, 3),
            "elevation_deg": round(elevation, 3),
            "above_horizon": elevation > -0.833,
        },
        "sun": {
            "ecliptic_longitude_deg": round(ecliptic, 3),
            "declination_deg": round(math.degrees(decl), 3),
            "equation_of_time_minutes": round(eq_time, 2),
        },
        "moon": _moon_state(instant),
        "sidereal_time_gmst_hours": round(gmst_hours, 4),
        "provenance": _prov(
            "ephemeris", now,
            note="computed NOAA-style solar geometry + synodic "
                 "moon; minutes-level, not arcsecond ephemeris"),
    }


def _noon(lat: float, lon: float, on: date) -> str:
    jd = _julian_day(datetime(on.year, on.month, on.day, 12,
                               tzinfo=timezone.utc))
    _, _, eq_time = _sun_coords(jd)
    minutes = (720.0 - 4.0 * lon - eq_time) % 1440.0
    h, rem = divmod(int(round(minutes * 60)), 3600)
    m, s = divmod(rem, 60)
    return f"{h % 24:02d}:{m:02d}:{s:02d}"


def _meal_row(meal: dict, *, full: bool) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": meal.get("idMeal"), "name": meal.get("strMeal"),
        "category": meal.get("strCategory"),
        "area": meal.get("strArea") or meal.get("strCountry"),
        "thumb": meal.get("strMealThumb"),
        "source": meal.get("strSource"),
        "video": meal.get("strYoutube"),
        "tags": meal.get("strTags"),
    }
    if full:
        ingredients = []
        for i in range(1, 21):
            name = (meal.get(f"strIngredient{i}") or "").strip()
            measure = (meal.get(f"strMeasure{i}") or "").strip()
            if name:
                ingredients.append({"ingredient": name,
                                    "measure": measure})
        row["ingredients"] = ingredients
        row["instructions"] = (meal.get("strInstructions")
                               or "").strip()[:6000]
    return row


def _recipe(query: str, ingredient: str, meal_id: str, limit: int,
            fetch: Callable, now: float) -> dict:
    base = "https://www.themealdb.com/api/json/v1/1"
    if meal_id:
        data = fetch(f"{base}/lookup.php?"
                     + urllib.parse.urlencode({"i": meal_id}))
        meals = data.get("meals") or []
        if not meals:
            raise ValueError(f"no recipe with id {meal_id}")
        rows = [_meal_row(meals[0], full=True)]
        mode = "lookup"
    elif ingredient:
        data = fetch(f"{base}/filter.php?"
                     + urllib.parse.urlencode({"i": ingredient}))
        meals = data.get("meals") or []
        rows = [_meal_row(m, full=False) for m in meals[:limit]]
        mode = "ingredient"
    else:
        data = fetch(f"{base}/search.php?"
                     + urllib.parse.urlencode({"s": query}))
        meals = data.get("meals") or []
        rows = [_meal_row(m, full=True) for m in meals[:limit]]
        mode = "search"
    return {"ok": True, "action": "recipe", "mode": mode,
            "count": len(rows), "recipes": rows,
            "zero_results_named": len(rows) == 0,
            "provenance": _prov("recipe", now)}


_NUTRIENTS = ("energy-kcal", "proteins", "carbohydrates", "sugars",
              "fat", "saturated-fat", "fiber", "salt", "sodium")


def _nutrition(query: str, barcode: str, limit: int,
               fetch: Callable, now: float) -> dict:
    fields = ("product_name,code,brands,nutriscore_grade,nova_group,"
              "nutriments,allergens_tags,quantity")
    if barcode:
        data = fetch("https://world.openfoodfacts.org/api/v2/"
                     f"product/{barcode}.json?"
                     + urllib.parse.urlencode({"fields": fields}))
        product = data.get("product")
        if not product:
            raise ValueError(f"no product for barcode {barcode}")
        products = [product]
        mode = "barcode"
    else:
        try:
            data = fetch("https://search.openfoodfacts.org/search?"
                         + urllib.parse.urlencode({
                             "q": query, "page_size": limit,
                             "fields": fields}))
            products = data.get("hits") or []
        except Exception:  # legacy search rung as fallback
            data = fetch(
                "https://world.openfoodfacts.org/cgi/search.pl?"
                + urllib.parse.urlencode({
                    "search_terms": query, "search_simple": 1,
                    "action": "process", "json": 1,
                    "page_size": limit, "fields": fields}))
            products = data.get("products") or []
        mode = "search"
    rows = []
    for p in products[:limit]:
        nutr = p.get("nutriments") or {}
        rows.append({
            "name": p.get("product_name"), "code": p.get("code"),
            "brands": p.get("brands"),
            "quantity": p.get("quantity"),
            "nutriscore_grade": p.get("nutriscore_grade"),
            "nova_group": p.get("nova_group"),
            "allergens": p.get("allergens_tags") or [],
            "per_100g": {k: nutr.get(f"{k}_100g")
                         for k in _NUTRIENTS
                         if nutr.get(f"{k}_100g") is not None},
        })
    return {"ok": True, "action": "nutrition", "mode": mode,
            "count": len(rows), "products": rows,
            "zero_results_named": len(rows) == 0,
            "provenance": _prov("nutrition", now)}


_QTY_RE = re.compile(
    r"^\s*(\d+\s+\d+/\d+|\d+/\d+|\d+(?:\.\d+)?)\s*(.*)$")
_UNICODE_FRAC = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3",
                 "⅔": "2/3", "⅛": "1/8"}


def _parse_qty(text: str) -> tuple[Fraction, str] | None:
    t = text.strip()
    for glyph, frac in _UNICODE_FRAC.items():
        t = t.replace(glyph, f" {frac}").strip()
    m = _QTY_RE.match(t)
    if not m:
        return None
    qty_text, rest = m.group(1), m.group(2).strip()
    try:
        if " " in qty_text:
            whole, frac = qty_text.split(None, 1)
            qty = Fraction(int(whole)) + Fraction(frac)
        else:
            qty = Fraction(qty_text)
    except (ValueError, ZeroDivisionError):
        return None
    return qty, rest


def _format_qty(qty: Fraction) -> str:
    if qty.denominator == 1:
        return str(qty.numerator)
    whole = qty.numerator // qty.denominator
    rem = qty - whole
    if whole and rem:
        return f"{whole} {rem.numerator}/{rem.denominator}"
    return f"{qty.numerator}/{qty.denominator}"


def scale_measure(measure: str, factor: Fraction) -> dict[str, Any]:
    parsed = _parse_qty(measure or "")
    if parsed is None:
        return {"measure": measure, "scaled": None,
                "parseable": False}
    qty, unit = parsed
    scaled = qty * factor
    return {"measure": measure,
            "scaled": (_format_qty(scaled)
                       + (f" {unit}" if unit else "")),
            "quantity": float(scaled), "unit": unit,
            "parseable": True}


def _meal_plan(query: str, meal_ids: list, factor: Fraction,
               limit: int, fetch: Callable, now: float) -> dict:
    base = "https://www.themealdb.com/api/json/v1/1"
    meals: list[dict] = []
    if meal_ids:
        for mid in meal_ids:
            data = fetch(f"{base}/lookup.php?"
                         + urllib.parse.urlencode({"i": mid}))
            found = data.get("meals") or []
            if not found:
                raise ValueError(f"no recipe with id {mid}")
            meals.append(found[0])
    else:
        data = fetch(f"{base}/search.php?"
                     + urllib.parse.urlencode({"s": query}))
        meals = (data.get("meals") or [])[:limit]
        if not meals:
            raise ValueError(f"no recipes match {query!r}")
    plans = []
    shopping: dict[tuple[str, str], Fraction] = {}
    unparseable = []
    for meal in meals:
        row = _meal_row(meal, full=True)
        scaled_ingredients = []
        for ing in row["ingredients"]:
            scaled = scale_measure(ing["measure"], factor)
            scaled_ingredients.append(
                {"ingredient": ing["ingredient"], **scaled})
            if scaled["parseable"]:
                key = (ing["ingredient"].strip().lower(),
                       scaled["unit"].strip().lower())
                qty, _ = _parse_qty(ing["measure"])
                shopping[key] = shopping.get(key, Fraction(0)) \
                    + qty * factor
            else:
                unparseable.append(
                    {"recipe": row["name"],
                     "ingredient": ing["ingredient"],
                     "measure": ing["measure"]})
        plans.append({"id": row["id"], "name": row["name"],
                      "ingredients": scaled_ingredients})
    shopping_list = [
        {"ingredient": name, "unit": unit,
         "quantity": _format_qty(qty),
         "quantity_decimal": float(qty)}
        for (name, unit), qty in sorted(shopping.items())]
    return {"ok": True, "action": "meal_plan",
            "serving_factor": float(factor),
            "recipes": plans, "shopping_list": shopping_list,
            "unparseable_measures": unparseable,
            "note": "quantities scaled by exact fraction "
                    "arithmetic; unparseable measures carried "
                    "verbatim, never guessed",
            "provenance": _prov("meal_plan", now)}


def ocean_food(
    action: str = "status", query: str = "", text: str = "",
    latitude: Any = None, longitude: Any = None,
    station: str = "", days: Any = 3, limit: Any = 10,
    ingredient: str = "", meal_id: str = "", barcode: str = "",
    meal_ids: str = "", factor: Any = 1, on: str = "",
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
        station = parsed.get("station", station)
        days = parsed.get("days", days)
        query = parsed.get("query", query)
        ingredient = parsed.get("ingredient", ingredient)
        barcode = parsed.get("barcode", barcode)
        on = parsed.get("on", on)
    now = _now()
    fetch = _fetch or _fetch_json
    if action == "status":
        return {"ok": True, "action": "status",
                "sources": _SOURCES, "actions": list(ACTIONS),
                "caps": {"limit": MAX_LIMIT,
                         "query_chars": MAX_QUERY,
                         "tide_days": "1..7",
                         "meal_plan_recipes": MAX_RECIPES,
                         "serving_factor": "0.1..10"},
                "provenance": _prov("ephemeris", now,
                                    network="none claimed")}
    if action == "sources":
        return {"ok": True, "action": "sources",
                "sources": _SOURCES,
                "allowed_hosts": sorted(ALLOWED_HOSTS)}
    limit_v = _int("limit", limit, 1, MAX_LIMIT)
    if isinstance(limit_v, dict):
        return limit_v
    try:
        if action == "ocean":
            point = _point(latitude, longitude)
            if isinstance(point, dict):
                return point
            return _ocean(point[0], point[1], fetch, now)
        if action == "tides":
            if not isinstance(station, str) \
                    or not re.fullmatch(r"\d{6,8}", station.strip()):
                return _bad("station must be a 6-8 digit NOAA "
                            "CO-OPS station id, e.g. 9414290")
            days_v = _int("days", days, 1, 7)
            if isinstance(days_v, dict):
                return days_v
            return _tides(station.strip(), days_v, fetch, now)
        if action == "ephemeris":
            point = _point(latitude, longitude)
            if isinstance(point, dict):
                return point
            if on:
                try:
                    on_d = date.fromisoformat(on.strip())
                except (ValueError, AttributeError):
                    return _bad(f"on must be YYYY-MM-DD, got {on!r}")
            else:
                on_d = datetime.fromtimestamp(
                    now, timezone.utc).date()
            return _ephemeris(point[0], point[1], on_d, now)
        if action == "recipe":
            if meal_id:
                if not re.fullmatch(r"\d{1,10}", str(meal_id).strip()):
                    return _bad("meal_id must be numeric")
                return _recipe("", "", str(meal_id).strip(),
                               limit_v, fetch, now)
            if ingredient:
                ing = _query_text("ingredient", ingredient)
                if isinstance(ing, dict):
                    return ing
                return _recipe("", ing.replace(" ", "_"), "",
                               limit_v, fetch, now)
            q = _query_text("query", query)
            if isinstance(q, dict):
                return q
            return _recipe(q, "", "", limit_v, fetch, now)
        if action == "nutrition":
            if barcode:
                if not re.fullmatch(r"\d{8,14}",
                                    str(barcode).strip()):
                    return _bad("barcode must be 8-14 digits")
                return _nutrition("", str(barcode).strip(),
                                  limit_v, fetch, now)
            q = _query_text("query", query)
            if isinstance(q, dict):
                return q
            return _nutrition(q, "", limit_v, fetch, now)
        if action == "meal_plan":
            factor_v = _num("factor", factor, 0.1, 10.0)
            if isinstance(factor_v, dict):
                return factor_v
            frac = Fraction(factor_v).limit_denominator(100)
            ids = [s.strip() for s in str(meal_ids).split(",")
                   if s.strip()]
            if len(ids) > MAX_RECIPES:
                return _bad(f"meal_ids capped at {MAX_RECIPES} "
                            "recipes")
            for mid in ids:
                if not re.fullmatch(r"\d{1,10}", mid):
                    return _bad(f"meal id {mid!r} must be numeric")
            if not ids:
                q = _query_text("query", query)
                if isinstance(q, dict):
                    return q
                return _meal_plan(q, [], frac,
                                  min(limit_v, MAX_RECIPES),
                                  fetch, now)
            return _meal_plan("", ids, frac, limit_v, fetch, now)
        if action == "coastal_brief":
            point = _point(latitude, longitude)
            if isinstance(point, dict):
                return point
            lat, lon = point
            if on:
                try:
                    on_d = date.fromisoformat(on.strip())
                except (ValueError, AttributeError):
                    return _bad(f"on must be YYYY-MM-DD, got {on!r}")
            else:
                on_d = datetime.fromtimestamp(
                    now, timezone.utc).date()
            brief: dict[str, Any] = {
                "ok": True, "action": "coastal_brief",
                "point": {"latitude": lat, "longitude": lon},
                "ephemeris": _ephemeris(lat, lon, on_d, now),
                "rungs_failed": {},
            }
            try:
                brief["ocean"] = _ocean(lat, lon, fetch, now)
            except Exception as exc:  # noqa: BLE001
                brief["rungs_failed"]["ocean"] = str(exc)[:300]
            if station:
                if not re.fullmatch(r"\d{6,8}",
                                    str(station).strip()):
                    return _bad("station must be a 6-8 digit NOAA "
                                "CO-OPS station id")
                days_v = _int("days", days, 1, 7)
                if isinstance(days_v, dict):
                    return days_v
                try:
                    brief["tides"] = _tides(str(station).strip(),
                                            days_v, fetch, now)
                except Exception as exc:  # noqa: BLE001
                    brief["rungs_failed"]["tides"] = str(exc)[:300]
            else:
                brief["tides"] = None
                brief["tides_note"] = (
                    "no station given; NOAA tides are "
                    "station-scoped, none invented")
            brief["provenance"] = _prov("coastal_brief", now)
            return brief
    except Exception as exc:  # noqa: BLE001 - rung named, not faked
        return _rung(f"{action} rung failed: {exc}")
    return _bad(f"unhandled action {action!r}")


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "ocean_food",
        description=(
            "Sea-sky-kitchen department: ocean waves/swell/sea "
            "temperature (Open-Meteo marine), NOAA station tide "
            "predictions + observed water level, computed "
            "ephemeris (sun position, twilight, moon, sidereal), "
            "recipes (TheMealDB), nutrition (Open Food Facts), "
            "meal-plan scaling + shopping-list composition, "
            "coastal briefs, provenance on every row, rung-down "
            "named. Plain words: 'waves at 6.45, 3.39', 'tides "
            "at station 9414290', 'recipe for chicken curry', "
            "'nutrition for jollof'. Actions: status|sources|"
            "ocean|tides|ephemeris|recipe|nutrition|meal_plan|"
            "coastal_brief|ask."),
        capability=Capability.NET_OUT,
        action_capabilities={
            "status": Capability.MEM_READ,
            "sources": Capability.MEM_READ,
            "ocean": Capability.NET_OUT,
            "tides": Capability.NET_OUT,
            "ephemeris": Capability.MEM_READ,
            "recipe": Capability.NET_OUT,
            "nutrition": Capability.NET_OUT,
            "meal_plan": Capability.NET_OUT,
            "coastal_brief": Capability.NET_OUT,
            "ask": Capability.NET_OUT,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["geo.point", "text.query", "time.range"],
            "outputs": ["ocean.state", "ocean.tides",
                        "earth.ephemeris", "food.recipe",
                        "food.nutrition", "food.meal_plan"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|sources|ocean|tides|"
                      "ephemeris|recipe|nutrition|meal_plan|"
                      "coastal_brief|ask",
            "query": "str — recipe/nutrition search (<=200 chars)",
            "text": "str — plain words for ask",
            "latitude": "float — -90..90",
            "longitude": "float — -180..180",
            "station": "str — NOAA CO-OPS station id, 6-8 digits",
            "days": "int — tide window 1..7",
            "limit": "int — page size 1..25",
            "ingredient": "str — main-ingredient recipe filter",
            "meal_id": "str — TheMealDB recipe id lookup",
            "barcode": "str — product barcode 8-14 digits",
            "meal_ids": "str — comma-separated recipe ids (<=8)",
            "factor": "float — serving scale 0.1..10",
            "on": "str — ephemeris date YYYY-MM-DD",
        },
        examples=["waves at 6.45, 3.39",
                  "tides at station 9414290",
                  "ephemeris at 6.45, 3.39",
                  "recipe for chicken curry",
                  "nutrition for jollof"],
    )
    def ocean_food_tool(
            action: str = "status", query: str = "",
            text: str = "", latitude: Any = None,
            longitude: Any = None, station: str = "",
            days: Any = 3, limit: Any = 10, ingredient: str = "",
            meal_id: str = "", barcode: str = "",
            meal_ids: str = "", factor: Any = 1,
            on: str = "") -> dict[str, Any]:
        return ocean_food(
            action=action, query=query, text=text,
            latitude=latitude, longitude=longitude,
            station=station, days=days, limit=limit,
            ingredient=ingredient, meal_id=meal_id,
            barcode=barcode, meal_ids=meal_ids, factor=factor,
            on=on)
