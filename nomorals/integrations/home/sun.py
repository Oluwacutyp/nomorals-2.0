"""Sun-times provider — NOAA solar algorithm, computed locally (Wave 28).

Wave 27's routine engine consumes ``sun_times`` ({"sunrise": "06:12",
"sunset": "19:48"}) but nothing fed it.  This provider computes them
with the NOAA solar-calculator equations (fractional year, equation of
time, solar declination, hour angle at the conventional 90.833°
zenith — geometric horizon plus refraction and solar disc radius).
No network, no API key, no dependency: latitude/longitude/timezone in,
times out, accurate to about a minute at temperate latitudes, which is
what sunrise/sunset routines need.

Configuration (owner-set, never guessed): ``NM_HOME_LATITUDE``,
``NM_HOME_LONGITUDE``, ``NM_HOME_TZ_OFFSET_HOURS`` (local offset from
UTC, e.g. ``-7`` or ``1``; DST is the owner's offset to set, or pass a
``tzinfo``-derived offset per date via :meth:`SunTimesProvider.for_date`
``utc_offset_hours=``).  Unconfigured → :func:`provider_from_env`
returns ``None`` and surfaces say so by name instead of inventing a
location.

Polar day/night is data, not an error: ``polar`` is ``"day"``/``"night"``
and sunrise/sunset are ``None``; the engine feed then simply has no sun
event that day.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

__all__ = ["SunTimesProvider", "provider_from_env", "sun_times"]

#: Conventional sunrise/sunset zenith: 90° + 50' (refraction + disc).
_ZENITH_DEG = 90.833
_CIVIL_ZENITH_DEG = 96.0


def _hhmm(minutes: float) -> str:
    total = int(round(minutes)) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


@dataclass(frozen=True)
class SunTimesProvider:
    """NOAA sun times for one home location."""

    latitude: float
    longitude: float  # east positive
    utc_offset_hours: float = 0.0

    def __post_init__(self) -> None:
        if not -90.0 <= self.latitude <= 90.0:
            raise ValueError(f"latitude {self.latitude} out of [-90, 90]")
        if not -180.0 <= self.longitude <= 180.0:
            raise ValueError(
                f"longitude {self.longitude} out of [-180, 180]")
        if not -14.0 <= self.utc_offset_hours <= 14.0:
            raise ValueError(
                f"utc offset {self.utc_offset_hours} out of [-14, 14]")

    # ── NOAA core ────────────────────────────────────────────────────
    def _solar(self, day: date) -> tuple[float, float]:
        """(equation_of_time_minutes, declination_radians) for a date,
        NOAA fractional-year series evaluated at local noon."""
        start = date(day.year, 1, 1)
        doy = (day - start).days + 1
        leap = day.year % 4 == 0 and (
            day.year % 100 != 0 or day.year % 400 == 0)
        gamma = 2 * math.pi / (366 if leap else 365) * (doy - 1 + 0.5)
        eqtime = 229.18 * (
            0.000075 + 0.001868 * math.cos(gamma)
            - 0.032077 * math.sin(gamma)
            - 0.014615 * math.cos(2 * gamma)
            - 0.040849 * math.sin(2 * gamma))
        decl = (
            0.006918 - 0.399912 * math.cos(gamma)
            + 0.070257 * math.sin(gamma)
            - 0.006758 * math.cos(2 * gamma)
            + 0.000907 * math.sin(2 * gamma)
            - 0.002697 * math.cos(3 * gamma)
            + 0.00148 * math.sin(3 * gamma))
        return eqtime, decl

    def _hour_angle_deg(self, decl: float, zenith_deg: float
                        ) -> float | None:
        """Hour angle (degrees) at which the sun crosses ``zenith``;
        ``None`` when it never does that day (polar day/night)."""
        lat = math.radians(self.latitude)
        cos_ha = (math.cos(math.radians(zenith_deg))
                  / (math.cos(lat) * math.cos(decl))
                  - math.tan(lat) * math.tan(decl))
        if cos_ha > 1.0 or cos_ha < -1.0:
            return None
        return math.degrees(math.acos(cos_ha))

    def for_date(self, day: date, *,
                 utc_offset_hours: float | None = None
                 ) -> dict[str, Any]:
        """Sun times for one local date, as data.

        ``sunrise``/``sunset``/``solar_noon``/twilights are local
        ``"HH:MM"`` (the routine engine's shape); ``*_minutes`` carry
        the unrounded local minutes-of-day for callers that schedule.
        """
        offset = (self.utc_offset_hours if utc_offset_hours is None
                  else utc_offset_hours)
        eqtime, decl = self._solar(day)
        # Solar noon, local minutes: 720 - 4*lon - eqtime + 60*offset.
        noon = 720.0 - 4.0 * self.longitude - eqtime + 60.0 * offset
        out: dict[str, Any] = {
            "date": day.isoformat(),
            "latitude": self.latitude, "longitude": self.longitude,
            "utc_offset_hours": offset,
            "solar_noon": _hhmm(noon), "solar_noon_minutes": round(noon, 2),
            "polar": None, "sunrise": None, "sunset": None,
            "sunrise_minutes": None, "sunset_minutes": None,
            "day_length_minutes": None,
            "civil_dawn": None, "civil_dusk": None,
        }
        ha = self._hour_angle_deg(decl, _ZENITH_DEG)
        if ha is None:
            # Sun never crosses the horizon: above all day or below.
            lat = math.radians(self.latitude)
            noon_alt = 90.0 - abs(math.degrees(lat) - math.degrees(decl))
            out["polar"] = "day" if noon_alt > -0.833 else "night"
            out["day_length_minutes"] = (
                1440.0 if out["polar"] == "day" else 0.0)
            return out
        sunrise, sunset = noon - 4.0 * ha, noon + 4.0 * ha
        out.update({
            "sunrise": _hhmm(sunrise), "sunset": _hhmm(sunset),
            "sunrise_minutes": round(sunrise, 2),
            "sunset_minutes": round(sunset, 2),
            "day_length_minutes": round(sunset - sunrise, 2),
        })
        civil = self._hour_angle_deg(decl, _CIVIL_ZENITH_DEG)
        if civil is not None:
            out["civil_dawn"] = _hhmm(noon - 4.0 * civil)
            out["civil_dusk"] = _hhmm(noon + 4.0 * civil)
        return out

    def engine_feed(self, day: date | None = None, **kw: Any
                    ) -> dict[str, str]:
        """The ``RoutineEngine.sun_times`` shape for a date (today by
        default, in the provider's offset).  Polar days feed ``{}`` —
        no sun event exists to fire on, and none is fabricated."""
        if day is None:
            day = (datetime.now() + timedelta(
                hours=self.utc_offset_hours
                - datetime.now().astimezone().utcoffset().total_seconds()
                / 3600.0)).date()
        times = self.for_date(day, **kw)
        return {k: times[k] for k in ("sunrise", "sunset") if times[k]}

    def status(self, day: date | None = None) -> dict[str, Any]:
        return {"configured": True, **self.for_date(day or date.today())}


def sun_times(latitude: float, longitude: float, day: date, *,
              utc_offset_hours: float = 0.0) -> dict[str, Any]:
    """One-shot convenience over :class:`SunTimesProvider`."""
    return SunTimesProvider(latitude, longitude, utc_offset_hours
                            ).for_date(day)


def provider_from_env(env: Any = None) -> SunTimesProvider | None:
    """Build from ``NM_HOME_LATITUDE`` / ``NM_HOME_LONGITUDE`` /
    ``NM_HOME_TZ_OFFSET_HOURS``; ``None`` when unconfigured (a named
    absence surfaces report), ``ValueError`` when set-but-invalid."""
    env = os.environ if env is None else env
    lat, lon = env.get("NM_HOME_LATITUDE"), env.get("NM_HOME_LONGITUDE")
    if lat is None or lon is None or str(lat).strip() == "" \
            or str(lon).strip() == "":
        return None
    try:
        return SunTimesProvider(
            float(lat), float(lon),
            float(env.get("NM_HOME_TZ_OFFSET_HOURS") or 0.0))
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"NM_HOME_LATITUDE/LONGITUDE/TZ_OFFSET_HOURS invalid: {exc}"
        ) from exc
