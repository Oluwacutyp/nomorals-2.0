"""Faith organ: prayer times + Quran lookup, Devon's own.

Wave-1 pakidev parity (prayertimes + quran endpoints), built native
instead of wrapped:

* Prayer times are COMPUTED locally from solar position — no API,
  no key, works offline once coordinates are known. Calculation
  methods carry their real Fajr/Isha angles (MWL, ISNA, Egypt,
  Makkah, Karachi, Tehran, Jafari, Diyanet, Gulf, Kuwait, Qatar,
  Singapore, France, Russia); Asr shadow factor 1 (Shafi'i) or 2
  (Hanafi); high-latitude nights use the angle-based portion rule
  and say so. Place names geocode through the same keyless
  Open-Meteo rung the weather tool uses; raw lat/lon + IANA zone
  always work with zero network. Qibla bearing and the tabular
  (arithmetic) Hijri date ride along, labelled as what they are.
* Quran text is quoted exactly from a named edition served by the
  keyless alquran.cloud rung, reference + edition attributed in
  every reply — never paraphrased, never invented. Surah metadata
  (names, ayah counts, 6,236 ayahs total) is embedded so reference
  validation, surah listing and random-ayah addressing work
  offline; only the quoted text itself needs the network, and an
  unreachable rung is a named error, not a fabricated verse.

Plain words are the surface: "prayer times in Lagos", "when is
Maghrib in Accra", "quran 2:255", "search the quran for patience"
reach these tools through the brain on every chat surface, and
``GET /v1/devon/prayer`` / ``GET /v1/devon/quran`` serve the same
organs over Devon's own endpoints.
"""

from __future__ import annotations

import json
import math
import random
import re
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

__all__ = [
    "METHODS",
    "SURAHS",
    "TOTAL_AYAHS",
    "compute_prayer_times",
    "hijri_from_gregorian",
    "next_prayer",
    "parse_quran_ref",
    "qibla_bearing",
    "quran_ayah",
    "quran_search",
    "quran_surah",
    "register",
    "surah_by_name",
]

# ---------------------------------------------------------------------------
# Prayer times: solar computation
# ---------------------------------------------------------------------------

#: Calculation methods: Fajr/Isha depression angles in degrees.
#: ``isha_minutes`` methods fix Isha that many minutes after Maghrib
#: (Makkah/Gulf/Qatar convention) instead of an angle. ``maghrib``
#: is a depression angle where the method defines one (Tehran,
#: Jafari); otherwise Maghrib is sunset.
METHODS: dict[str, dict[str, Any]] = {
    "mwl": {"label": "Muslim World League", "fajr": 18.0, "isha": 17.0},
    "isna": {"label": "ISNA (North America)", "fajr": 15.0, "isha": 15.0},
    "egypt": {"label": "Egyptian General Authority", "fajr": 19.5,
              "isha": 17.5},
    "makkah": {"label": "Umm al-Qura (Makkah)", "fajr": 18.5,
               "isha_minutes": 90},
    "karachi": {"label": "Univ. of Islamic Sciences, Karachi",
                "fajr": 18.0, "isha": 18.0},
    "tehran": {"label": "Institute of Geophysics, Tehran", "fajr": 17.7,
               "isha": 14.0, "maghrib": 4.5},
    "jafari": {"label": "Shia Ithna-Ashari (Jafari)", "fajr": 16.0,
               "isha": 14.0, "maghrib": 4.0},
    "diyanet": {"label": "Diyanet (Turkey)", "fajr": 18.0, "isha": 17.0},
    "gulf": {"label": "Gulf region", "fajr": 19.5, "isha_minutes": 90},
    "kuwait": {"label": "Kuwait", "fajr": 18.0, "isha": 17.5},
    "qatar": {"label": "Qatar", "fajr": 18.0, "isha_minutes": 90},
    "singapore": {"label": "Singapore (MUIS)", "fajr": 20.0, "isha": 18.0},
    "france": {"label": "France (UOIF)", "fajr": 12.0, "isha": 12.0},
    "russia": {"label": "Russia", "fajr": 16.0, "isha": 15.0},
}

_PRAYER_ORDER = ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")
_PRAYER_LABELS = {
    "fajr": "Fajr", "sunrise": "Sunrise", "dhuhr": "Dhuhr",
    "asr": "Asr", "maghrib": "Maghrib", "isha": "Isha",
}

#: Kaaba coordinates for the qibla bearing.
_KAABA = (21.4225, 39.8262)


def _julian_day(d: date) -> float:
    """Julian day number for a Gregorian date (at noon UTC basis)."""
    y, m = d.year, d.month
    if m <= 2:
        y -= 1
        m += 12
    a = y // 100
    b = 2 - a + a // 4
    return (int(365.25 * (y + 4716)) + int(30.6001 * (m + 1))
            + d.day + b - 1524.5)


def _sun_position(jd: float) -> tuple[float, float]:
    """(declination degrees, equation of time hours) for a Julian day."""
    d = jd - 2451545.0
    g = math.radians((357.529 + 0.98560028 * d) % 360.0)
    q = (280.459 + 0.98564736 * d) % 360.0
    lon = math.radians((q + 1.915 * math.sin(g)
                        + 0.020 * math.sin(2 * g)) % 360.0)
    e = math.radians(23.439 - 0.00000036 * d)
    ra = math.degrees(math.atan2(math.cos(e) * math.sin(lon),
                                 math.cos(lon))) / 15.0
    decl = math.degrees(math.asin(math.sin(e) * math.sin(lon)))
    eqt = q / 15.0 - (ra % 24.0)
    if eqt > 12.0:
        eqt -= 24.0
    return decl, eqt


def _hour_angle_hours(lat: float, decl: float, angle: float) -> float | None:
    """Hours from solar noon when the sun is ``angle`` degrees below
    the horizon (negative angle = above, for Asr altitude). None
    when the sun never reaches that angle on this date."""
    lat_r, decl_r = math.radians(lat), math.radians(decl)
    cos_h = ((math.sin(math.radians(-angle))
              - math.sin(lat_r) * math.sin(decl_r))
             / (math.cos(lat_r) * math.cos(decl_r)))
    if cos_h < -1.0 or cos_h > 1.0:
        return None
    return math.degrees(math.acos(cos_h)) / 15.0


def _asr_altitude(lat: float, decl: float, factor: int) -> float:
    """Sun altitude (degrees) at Asr for a shadow factor."""
    return math.degrees(math.atan(
        1.0 / (factor + math.tan(math.radians(abs(lat - decl))))))


def compute_prayer_times(
    lat: float,
    lon: float,
    on: date,
    tz_name: str = "UTC",
    method: str = "mwl",
    asr_factor: int = 1,
) -> dict[str, Any]:
    """Compute one day's prayer times at coordinates.

    Returns ``{prayer: "HH:MM"}`` in the named IANA zone plus the
    method, qibla bearing and any high-latitude adjustment applied.
    Pure computation: no network, deterministic for given inputs.
    """
    if not -90.0 <= lat <= 90.0:
        raise ValueError(f"latitude {lat} out of range -90..90")
    if not -180.0 <= lon <= 180.0:
        raise ValueError(f"longitude {lon} out of range -180..180")
    spec = METHODS.get((method or "mwl").strip().lower())
    if spec is None:
        raise ValueError(
            f"unknown method {method!r} (want one of "
            + ", ".join(sorted(METHODS)) + ")")
    if asr_factor not in (1, 2):
        raise ValueError("asr_factor must be 1 (Shafi'i) or 2 (Hanafi)")
    try:
        zone = ZoneInfo(tz_name)
    except Exception as exc:
        raise ValueError(f"unknown timezone {tz_name!r}") from exc
    # UTC offset of the zone on that date (DST-aware, midday sample).
    offset = datetime(on.year, on.month, on.day, 12,
                      tzinfo=zone).utcoffset()
    tz_hours = (offset.total_seconds() / 3600.0) if offset else 0.0

    decl, eqt = _sun_position(_julian_day(on) - lon / (15.0 * 24.0))
    noon = 12.0 - eqt - lon / 15.0 + tz_hours

    def at(angle: float, before: bool) -> float | None:
        span = _hour_angle_hours(lat, decl, angle)
        if span is None:
            return None
        return noon - span if before else noon + span

    times: dict[str, float | None] = {
        "fajr": at(float(spec["fajr"]), True),
        "sunrise": at(0.833, True),
        "dhuhr": noon,
        "asr": at(-_asr_altitude(lat, decl, asr_factor), False),
        "maghrib": at(float(spec.get("maghrib", 0.833)), False),
        "isha": None,
    }
    if "isha_minutes" in spec:
        if times["maghrib"] is not None:
            times["isha"] = times["maghrib"] + spec["isha_minutes"] / 60.0
    else:
        times["isha"] = at(float(spec["isha"]), False)

    # High latitude: the sun never dips to the Fajr/Isha angle (or
    # never rises/sets). Angle-based portion of the night: Fajr and
    # Isha sit angle/60 of the sunset->sunrise night from its ends.
    adjusted: list[str] = []
    sunset = at(0.833, False)
    if times["sunrise"] is None or sunset is None:
        # Polar day/night: anchor on the nearest latitude where the
        # sun still crosses the horizon, and say so in the result.
        same = 48.5 if lat >= 0 else -48.5
        for probe in (same, -same):
            decl_p, _ = _sun_position(_julian_day(on))
            if _hour_angle_hours(probe, decl_p, 0.833) is not None:
                inner = compute_prayer_times(
                    probe, lon, on, tz_name, method, asr_factor)
                inner["adjusted"] = [
                    f"polar day/night at latitude {lat}: times "
                    f"computed at latitude {probe} (nearest-latitude "
                    "rule)"]
                return inner
    night = (24.0 - (sunset - times["sunrise"])) if (
        sunset is not None and times["sunrise"] is not None) else None
    if night is not None:
        if times["fajr"] is None:
            portion = float(spec["fajr"]) / 60.0 * night
            times["fajr"] = times["sunrise"] - portion
            adjusted.append(
                "Fajr by angle-based portion of the night "
                "(high latitude)")
        if times["isha"] is None and "isha" in spec:
            portion = float(spec["isha"]) / 60.0 * night
            times["isha"] = sunset + portion
            adjusted.append(
                "Isha by angle-based portion of the night "
                "(high latitude)")
        if times["maghrib"] is None:
            times["maghrib"] = sunset
            adjusted.append("Maghrib at sunset (high latitude)")
    # Sun never climbs to the Asr altitude: midpoint Dhuhr-Maghrib
    # is the documented fallback, named rather than hidden.
    if times["asr"] is None and times["maghrib"] is not None:
        times["asr"] = (noon + times["maghrib"]) / 2.0
        adjusted.append(
            "Asr at Dhuhr-Maghrib midpoint (sun below Asr "
            "altitude all day)")

    def fmt(hours: float | None) -> str | None:
        if hours is None:
            return None
        total = int(round((hours % 24.0) * 60.0)) % (24 * 60)
        return f"{total // 60:02d}:{total % 60:02d}"

    return {
        "date": on.isoformat(),
        "timezone": tz_name,
        "method": (method or "mwl").strip().lower(),
        "method_label": spec["label"],
        "asr_factor": asr_factor,
        "latitude": lat,
        "longitude": lon,
        "times": {name: fmt(times[name]) for name in _PRAYER_ORDER},
        "qibla_degrees": round(qibla_bearing(lat, lon), 1),
        "adjusted": adjusted,
        "source": "computed locally from solar position (no API)",
    }


def qibla_bearing(lat: float, lon: float) -> float:
    """Initial great-circle bearing (degrees from north) to the Kaaba."""
    lat_r = math.radians(lat)
    kaaba_lat, kaaba_lon = (math.radians(_KAABA[0]),
                            math.radians(_KAABA[1]))
    d_lon = kaaba_lon - math.radians(lon)
    x = math.sin(d_lon)
    y = (math.cos(lat_r) * math.tan(kaaba_lat)
         - math.sin(lat_r) * math.cos(d_lon))
    return math.degrees(math.atan2(x, y)) % 360.0


def next_prayer(result: dict[str, Any],
                now: datetime | None = None) -> dict[str, Any] | None:
    """The next prayer after ``now`` (zone-local), wrapping to
    tomorrow's Fajr recomputed for tomorrow's date (not today's
    clock time carried over)."""
    try:
        zone = ZoneInfo(result["timezone"])
    except Exception as exc:
        raise ValueError(
            f"unknown timezone {result['timezone']!r}") from exc
    moment = now.astimezone(zone) if now else datetime.now(zone)
    today = date.fromisoformat(result["date"])
    for name in _PRAYER_ORDER:
        if name == "sunrise":
            continue
        hhmm = result["times"].get(name)
        if not hhmm:
            continue
        hour, minute = (int(part) for part in hhmm.split(":"))
        when = datetime(today.year, today.month, today.day,
                        hour, minute, tzinfo=zone)
        if when > moment:
            return {"prayer": _PRAYER_LABELS[name], "at": hhmm,
                    "in_minutes": int((when - moment).total_seconds()
                                      // 60)}
    tomorrow = today + timedelta(days=1)
    fajr = compute_prayer_times(
        float(result["latitude"]), float(result["longitude"]),
        tomorrow, result["timezone"], result.get("method", "mwl"),
        int(result.get("asr_factor", 1)))["times"].get("fajr")
    in_minutes = None
    if fajr:
        hour, minute = (int(part) for part in fajr.split(":"))
        when = datetime(tomorrow.year, tomorrow.month, tomorrow.day,
                        hour, minute, tzinfo=zone)
        in_minutes = int((when - moment).total_seconds() // 60)
    return {"prayer": "Fajr", "at": fajr,
            "in_minutes": in_minutes, "tomorrow": True}


# ---------------------------------------------------------------------------
# Hijri (tabular / arithmetic Islamic calendar)
# ---------------------------------------------------------------------------

_HIJRI_MONTHS = (
    "Muharram", "Safar", "Rabi' al-Awwal", "Rabi' al-Thani",
    "Jumada al-Ula", "Jumada al-Akhirah", "Rajab", "Sha'ban",
    "Ramadan", "Shawwal", "Dhu al-Qa'dah", "Dhu al-Hijjah",
)


def hijri_from_gregorian(on: date) -> dict[str, Any]:
    """Tabular Hijri date. Arithmetic calendar: moon-sighting
    calendars can differ by a day, and the result says so."""
    jd = int(_julian_day(on) + 0.5)
    # Days since the Islamic epoch (16 July 622 CE, Julian).
    days = jd - 1948440
    year = (30 * days + 10646) // 10631
    year_start = (year - 1) * 354 + (3 + 11 * year) // 30
    day_of_year = days - year_start
    month = min(12, (2 * day_of_year) // 59 + 1)
    month_start = (month - 1) * 29 + month // 2
    day = day_of_year - month_start + 1
    if day > 30:  # arithmetic edge at year end
        day = 30
    return {
        "day": day,
        "month": month,
        "month_name": _HIJRI_MONTHS[month - 1],
        "year": year,
        "label": f"{day} {_HIJRI_MONTHS[month - 1]} {year} AH",
        "calendar": "tabular (arithmetic); sighting may differ by a day",
    }


# ---------------------------------------------------------------------------
# Quran: embedded metadata + exact-text rung
# ---------------------------------------------------------------------------

#: (transliterated name, English meaning, ayah count) for all 114
#: surahs. Factual metadata, embedded for offline validation.
SURAHS: tuple[tuple[str, str, int], ...] = (
    ("Al-Fatihah", "The Opener", 7), ("Al-Baqarah", "The Cow", 286),
    ("Aal-e-Imran", "Family of Imran", 200),
    ("An-Nisa", "The Women", 176), ("Al-Ma'idah", "The Table Spread", 120),
    ("Al-An'am", "The Cattle", 165), ("Al-A'raf", "The Heights", 206),
    ("Al-Anfal", "The Spoils of War", 75), ("At-Tawbah", "The Repentance", 129),
    ("Yunus", "Jonah", 109), ("Hud", "Hud", 123), ("Yusuf", "Joseph", 111),
    ("Ar-Ra'd", "The Thunder", 43), ("Ibrahim", "Abraham", 52),
    ("Al-Hijr", "The Rocky Tract", 99), ("An-Nahl", "The Bee", 128),
    ("Al-Isra", "The Night Journey", 111), ("Al-Kahf", "The Cave", 110),
    ("Maryam", "Mary", 98), ("Ta-Ha", "Ta-Ha", 135),
    ("Al-Anbiya", "The Prophets", 112), ("Al-Hajj", "The Pilgrimage", 78),
    ("Al-Mu'minun", "The Believers", 118), ("An-Nur", "The Light", 64),
    ("Al-Furqan", "The Criterion", 77), ("Ash-Shu'ara", "The Poets", 227),
    ("An-Naml", "The Ant", 93), ("Al-Qasas", "The Stories", 88),
    ("Al-Ankabut", "The Spider", 69), ("Ar-Rum", "The Romans", 60),
    ("Luqman", "Luqman", 34), ("As-Sajdah", "The Prostration", 30),
    ("Al-Ahzab", "The Combined Forces", 73), ("Saba", "Sheba", 54),
    ("Fatir", "The Originator", 45), ("Ya-Sin", "Ya Sin", 83),
    ("As-Saffat", "Those Ranged in Ranks", 182), ("Sad", "The Letter Sad", 88),
    ("Az-Zumar", "The Troops", 75), ("Ghafir", "The Forgiver", 85),
    ("Fussilat", "Explained in Detail", 54),
    ("Ash-Shura", "The Consultation", 53), ("Az-Zukhruf", "The Ornaments of Gold", 89),
    ("Ad-Dukhan", "The Smoke", 59), ("Al-Jathiyah", "The Crouching", 37),
    ("Al-Ahqaf", "The Wind-Curved Sandhills", 35),
    ("Muhammad", "Muhammad", 38), ("Al-Fath", "The Victory", 29),
    ("Al-Hujurat", "The Rooms", 18), ("Qaf", "The Letter Qaf", 45),
    ("Adh-Dhariyat", "The Winnowing Winds", 60),
    ("At-Tur", "The Mount", 49), ("An-Najm", "The Star", 62),
    ("Al-Qamar", "The Moon", 55), ("Ar-Rahman", "The Most Merciful", 78),
    ("Al-Waqi'ah", "The Inevitable", 96), ("Al-Hadid", "The Iron", 29),
    ("Al-Mujadila", "The Pleading Woman", 22), ("Al-Hashr", "The Exile", 24),
    ("Al-Mumtahanah", "She Who Is Examined", 13),
    ("As-Saff", "The Ranks", 14), ("Al-Jumu'ah", "Friday", 11),
    ("Al-Munafiqun", "The Hypocrites", 11), ("At-Taghabun", "Mutual Disillusion", 18),
    ("At-Talaq", "Divorce", 12), ("At-Tahrim", "The Prohibition", 12),
    ("Al-Mulk", "The Sovereignty", 30), ("Al-Qalam", "The Pen", 52),
    ("Al-Haqqah", "The Reality", 52), ("Al-Ma'arij", "The Ascending Stairways", 44),
    ("Nuh", "Noah", 28), ("Al-Jinn", "The Jinn", 28),
    ("Al-Muzzammil", "The Enshrouded One", 20),
    ("Al-Muddaththir", "The Cloaked One", 56),
    ("Al-Qiyamah", "The Resurrection", 40), ("Al-Insan", "The Man", 31),
    ("Al-Mursalat", "The Emissaries", 50), ("An-Naba", "The Tidings", 40),
    ("An-Nazi'at", "Those Who Drag Forth", 46), ("'Abasa", "He Frowned", 42),
    ("At-Takwir", "The Overthrowing", 29), ("Al-Infitar", "The Cleaving", 19),
    ("Al-Mutaffifin", "The Defrauders", 36), ("Al-Inshiqaq", "The Splitting Open", 25),
    ("Al-Buruj", "The Mansions of the Stars", 22),
    ("At-Tariq", "The Night Star", 17), ("Al-A'la", "The Most High", 19),
    ("Al-Ghashiyah", "The Overwhelming", 26), ("Al-Fajr", "The Dawn", 30),
    ("Al-Balad", "The City", 20), ("Ash-Shams", "The Sun", 15),
    ("Al-Layl", "The Night", 21), ("Ad-Duha", "The Morning Hours", 11),
    ("Ash-Sharh", "The Relief", 8), ("At-Tin", "The Fig", 8),
    ("Al-'Alaq", "The Clot", 19), ("Al-Qadr", "The Night of Decree", 5),
    ("Al-Bayyinah", "The Clear Proof", 8), ("Az-Zalzalah", "The Earthquake", 8),
    ("Al-'Adiyat", "The Courser", 11), ("Al-Qari'ah", "The Striking Hour", 11),
    ("At-Takathur", "Rivalry in Increase", 8), ("Al-'Asr", "The Declining Day", 3),
    ("Al-Humazah", "The Slanderer", 9), ("Al-Fil", "The Elephant", 5),
    ("Quraysh", "Quraysh", 4), ("Al-Ma'un", "Small Kindnesses", 7),
    ("Al-Kawthar", "The Abundance", 3), ("Al-Kafirun", "The Disbelievers", 6),
    ("An-Nasr", "The Divine Support", 3), ("Al-Masad", "The Palm Fiber", 5),
    ("Al-Ikhlas", "The Sincerity", 4), ("Al-Falaq", "The Daybreak", 5),
    ("An-Nas", "Mankind", 6),
)

TOTAL_AYAHS = sum(count for _name, _meaning, count in SURAHS)

#: Editions the tool will quote, by short name. Arabic Uthmani plus
#: English translations; the edition is named in every reply.
EDITIONS = {
    "asad": "en.asad",
    "sahih": "en.sahih",
    "pickthall": "en.pickthall",
    "yusufali": "en.yusufali",
    "arabic": "quran-uthmani",
}

_API = "https://api.alquran.cloud/v1"
_cache: dict[str, tuple[float, Any]] = {}
_CACHE_TTL = 3600.0

Fetcher = Callable[[str], Any]


def _fetch_json(url: str, timeout: float = 20.0) -> Any:
    cached = _cache.get(url)
    if cached and time.monotonic() - cached[0] < _CACHE_TTL:
        return cached[1]
    request = urllib.request.Request(
        url, headers={"User-Agent": "nomorals-devon-faith/1.0",
                      "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    _cache[url] = (time.monotonic(), payload)
    return payload


def _edition(name: str) -> str:
    key = (name or "asad").strip().lower()
    if key in EDITIONS:
        return EDITIONS[key]
    if key in EDITIONS.values():
        return key
    raise ValueError(
        f"unknown edition {name!r} (want one of "
        + ", ".join(sorted(EDITIONS)) + ")")


def _norm_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower().replace("al-", ""))


def surah_by_name(name: str) -> int | None:
    """Surah number (1-114) by transliterated name, tolerant of
    ``Al-`` prefixes, hyphens and apostrophes; None when unknown."""
    want = _norm_name(name or "")
    if not want:
        return None
    for index, (surah_name, _meaning, _count) in enumerate(SURAHS, 1):
        if _norm_name(surah_name) == want:
            return index
    return None


_REF_RE = re.compile(r"^\s*(\d{1,3})\s*[:.]\s*(\d{1,3})"
                     r"(?:\s*[-–]\s*(\d{1,3}))?\s*$")


def parse_quran_ref(ref: str) -> tuple[int, int, int]:
    """Parse ``surah:ayah[-ayah]`` (or ``Name ayah``) and validate
    against the embedded metadata. Returns (surah, first, last)."""
    text = (ref or "").strip()
    match = _REF_RE.match(text)
    if match:
        surah = int(match.group(1))
        first = int(match.group(2))
        last = int(match.group(3)) if match.group(3) else first
    else:
        named = re.match(r"^(.+?)\s+(\d{1,3})$", text)
        surah = surah_by_name(named.group(1)) if named else None
        if surah is None or named is None:
            raise ValueError(
                f"couldn't parse quran reference {ref!r} "
                "(want e.g. 2:255, 36:1-5, or 'Al-Kahf 10')")
        first = last = int(named.group(2))
    if not 1 <= surah <= 114:
        raise ValueError(f"surah {surah} out of range 1-114")
    count = SURAHS[surah - 1][2]
    if not 1 <= first <= count or not first <= last <= count:
        raise ValueError(
            f"{SURAHS[surah - 1][0]} has {count} ayahs; "
            f"{first}-{last} is out of range")
    return surah, first, last


def _payload_edition(data: dict[str, Any]) -> str | None:
    raw = data.get("edition")
    if isinstance(raw, dict):
        return raw.get("identifier")
    return raw if isinstance(raw, str) else None


def _ayah_payload(data: dict[str, Any], edition: str,
                  expect_surah: int | None = None,
                  expect_ayah: int | None = None) -> dict[str, Any]:
    """One ayah from the rung, verified against what was asked:
    a substituted surah/ayah/edition is a named error, never
    stamped with the requested attribution."""
    if not isinstance(data, dict) or not data.get("text"):
        raise ValueError("quran rung returned an unexpected payload")
    surah = data.get("surah") or {}
    if expect_surah is not None and surah.get("number") != expect_surah:
        raise ValueError(
            f"quran rung returned surah {surah.get('number')}, "
            f"asked for {expect_surah}; refusing to misattribute")
    if expect_ayah is not None \
            and data.get("numberInSurah") != expect_ayah:
        raise ValueError(
            f"quran rung returned ayah {data.get('numberInSurah')}, "
            f"asked for {expect_ayah}; refusing to misattribute")
    got_edition = _payload_edition(data)
    if got_edition is not None and got_edition != edition:
        raise ValueError(
            f"quran rung returned edition {got_edition}, "
            f"asked for {edition}; refusing to misattribute")
    return {
        "reference": f"{surah.get('number')}:{data.get('numberInSurah')}",
        "surah": surah.get("number"),
        "surah_name": surah.get("englishName"),
        "ayah": data.get("numberInSurah"),
        "text": data.get("text"),
        "edition": edition,
        "source": "alquran.cloud (keyless), quoted exactly",
    }


def quran_ayah(ref: str, edition: str = "asad",
               fetcher: Fetcher | None = None) -> dict[str, Any]:
    """One ayah or a short range, quoted exactly from the edition."""
    fetch = fetcher or _fetch_json
    ed = _edition(edition)
    surah, first, last = parse_quran_ref(ref)
    if last - first + 1 > 20:
        raise ValueError("range capped at 20 ayahs per reply; "
                         "ask for a shorter stretch")
    ayahs = []
    for ayah in range(first, last + 1):
        payload = fetch(f"{_API}/ayah/{surah}:{ayah}/{ed}")
        ayahs.append(_ayah_payload(payload.get("data"), ed,
                                   surah, ayah))
    name, meaning, _count = SURAHS[surah - 1]
    lines = [f"📖 Quran {surah}:{first}"
             + (f"-{last}" if last > first else "")
             + f" — {name} ({meaning}), edition {ed}"]
    lines += [f"{a['ayah']}. {a['text']}" for a in ayahs]
    return {"ok": True, "surah": surah, "surah_name": name,
            "edition": ed, "ayahs": ayahs, "text": "\n".join(lines)}


def quran_surah(number: int, edition: str = "asad",
                fetcher: Fetcher | None = None,
                limit: int = 20) -> dict[str, Any]:
    """A surah's opening stretch (capped) with its metadata."""
    fetch = fetcher or _fetch_json
    ed = _edition(edition)
    if not 1 <= int(number) <= 114:
        raise ValueError(f"surah {number} out of range 1-114")
    number = int(number)
    payload = fetch(f"{_API}/surah/{number}/{ed}")
    data = payload.get("data") or {}
    if data.get("number") != number:
        raise ValueError(
            f"quran rung returned surah {data.get('number')}, "
            f"asked for {number}; refusing to misattribute")
    got_edition = _payload_edition(data)
    if got_edition is not None and got_edition != ed:
        raise ValueError(
            f"quran rung returned edition {got_edition}, "
            f"asked for {ed}; refusing to misattribute")
    ayahs = [_ayah_payload(a, ed, number, index + 1)
             for index, a in enumerate(data.get("ayahs", [])[:limit])]
    name, meaning, count = SURAHS[number - 1]
    lines = [f"📖 Surah {number} {name} ({meaning}) — {count} ayahs, "
             f"edition {ed}"]
    lines += [f"{a['ayah']}. {a['text']}" for a in ayahs]
    if count > len(ayahs):
        lines.append(f"… first {len(ayahs)} of {count} ayahs; "
                     f"ask quran {number}:{len(ayahs) + 1} onwards")
    return {"ok": True, "surah": number, "surah_name": name,
            "meaning": meaning, "ayah_count": count, "edition": ed,
            "ayahs": ayahs, "text": "\n".join(lines)}


def quran_search(keyword: str, edition: str = "asad",
                 fetcher: Fetcher | None = None,
                 limit: int = 10) -> dict[str, Any]:
    """Keyword search over the edition's text, matches quoted."""
    fetch = fetcher or _fetch_json
    ed = _edition(edition)
    word = (keyword or "").strip()
    if not word:
        raise ValueError("search needs a keyword")
    payload = fetch(
        f"{_API}/search/{urllib.parse.quote(word)}/all/{ed}")
    data = payload.get("data")
    if not isinstance(data, dict) or "matches" not in data:
        raise ValueError(
            "quran search rung returned an unexpected payload "
            "(not a no-match result)")
    matches = data.get("matches") or []
    shown = [_ayah_payload(m, ed) for m in matches[:limit]]
    lines = [f"🔎 {len(matches)} match(es) for {word!r} in edition {ed}"]
    lines += [f"{m['reference']} ({m['surah_name']}): {m['text']}"
              for m in shown]
    return {"ok": True, "keyword": word, "edition": ed,
            "count": len(matches), "matches": shown,
            "text": "\n".join(lines)}


def _random_ref(rng: random.Random | None = None) -> str:
    pick = (rng or random).randint(1, TOTAL_AYAHS)
    for index, (_name, _meaning, count) in enumerate(SURAHS, 1):
        if pick <= count:
            return f"{index}:{pick}"
        pick -= count
    return "1:1"  # unreachable: TOTAL_AYAHS is the sum of counts


# ---------------------------------------------------------------------------
# Tool surface
# ---------------------------------------------------------------------------

def _place_coords(place: str) -> tuple[float, float, str, str]:
    """(lat, lon, tz, label) for a place name via keyless geocoding."""
    from ..agents.weather import GeocodeUnavailable, geocode
    try:
        found = geocode(place)
    except GeocodeUnavailable as exc:
        raise ValueError(
            f"geocoding unreachable for {place!r}; pass lat/lon + "
            "tz instead (prayer computation itself needs no network)"
        ) from exc
    if found is None:
        raise ValueError(f"couldn't find a place called {place!r}")
    return found.latitude, found.longitude, found.timezone, found.label


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "prayer_times",
        description=(
            "Islamic prayer times computed locally from solar "
            "position — no API, no key, offline once coordinates "
            "are known. Plain words: 'prayer times in Lagos', "
            "'when is Maghrib in Accra', 'next prayer in London'. "
            "Actions: today (default; place name or lat/lon+tz), "
            "date (a specific YYYY-MM-DD), next (next prayer + "
            "countdown), qibla (bearing to the Kaaba), hijri "
            "(tabular Hijri date), methods (calculation methods). "
            "Methods: mwl|isna|egypt|makkah|karachi|tehran|jafari|"
            "diyanet|gulf|kuwait|qatar|singapore|france|russia; "
            "asr_factor 1 Shafi'i / 2 Hanafi."
        ),
        capability=Capability.NET_OUT,
        needs_brain=False,
        read_only=True,
        parameters={
            "action": "str — today|date|next|qibla|hijri|methods",
            "place": "str — city name (geocoded keyless)",
            "lat": "float — latitude (with lon, skips geocoding)",
            "lon": "float — longitude",
            "tz": "str — IANA zone, e.g. Africa/Lagos",
            "date": "str — YYYY-MM-DD for action=date",
            "method": "str — calculation method (default mwl)",
            "asr_factor": "int — 1 Shafi'i (default) or 2 Hanafi",
        },
        examples=["prayer times in Lagos", "when is Maghrib in Accra",
                  "next prayer in London", "qibla from New York"],
    )
    def prayer_times(action: str = "today", place: str = "",
                     lat: float | None = None, lon: float | None = None,
                     tz: str = "", date: str = "", method: str = "mwl",
                     asr_factor: int = 1, **_: Any) -> dict[str, Any]:
        action = (action or "today").strip().lower()
        if action not in ("today", "date", "next", "qibla",
                          "hijri", "methods"):
            error = (f"unknown prayer_times action {action!r} "
                     "(want today|date|next|qibla|hijri|methods)")
            return {"ok": False, "error": error, "text": error}
        if action == "date" and not date:
            error = "prayer_times action=date needs date=YYYY-MM-DD"
            return {"ok": False, "error": error, "text": error}
        if action == "methods":
            return {"ok": True,
                    "methods": {key: spec["label"]
                                for key, spec in METHODS.items()},
                    "text": "🕌 Calculation methods: " + ", ".join(
                        f"{key} ({spec['label']})"
                        for key, spec in METHODS.items())}
        if action == "hijri":
            try:
                on = _parse_date(date) if date else _today(tz or "UTC")
            except ValueError as exc:
                return {"ok": False, "error": str(exc),
                        "text": str(exc)}
            hijri = hijri_from_gregorian(on)
            return {"ok": True, "date": on.isoformat(), "hijri": hijri,
                    "text": f"🌙 {on.isoformat()} is {hijri['label']} "
                            f"({hijri['calendar']})"}
        label = place
        if lat is None or lon is None:
            if not place:
                return {"ok": False,
                        "error": "prayer_times needs a place or lat/lon"}
            try:
                lat, lon, geo_tz, label = _place_coords(place)
            except ValueError as exc:
                return {"ok": False, "error": str(exc),
                        "text": str(exc)}
            tz = tz or geo_tz
        tz = tz or "UTC"
        if action == "qibla":
            bearing = round(qibla_bearing(float(lat), float(lon)), 1)
            return {"ok": True, "place": label or f"{lat},{lon}",
                    "qibla_degrees": bearing,
                    "text": f"🧭 Qibla from {label or f'{lat},{lon}'}: "
                            f"{bearing}° from north"}
        try:
            on = _parse_date(date) if action == "date" else _today(tz)
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "text": str(exc)}
        try:
            result = compute_prayer_times(
                float(lat), float(lon), on, tz, method,
                int(asr_factor or 1))
        except (ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc), "text": str(exc)}
        hijri = hijri_from_gregorian(on)
        lines = [f"🕌 Prayer times — {label or f'{lat},{lon}'} · "
                 f"{on.isoformat()} · {hijri['label']} · "
                 f"{result['method_label']} · {tz}"]
        lines += [f"{_PRAYER_LABELS[name]} {result['times'][name]}"
                  for name in _PRAYER_ORDER]
        lines.append(f"Qibla {result['qibla_degrees']}°")
        for note in result["adjusted"]:
            lines.append(f"⚠️ {note}")
        out: dict[str, Any] = {"ok": True, "place": label,
                               "hijri": hijri, **result}
        if action == "next":
            upcoming = next_prayer(result)
            out["next"] = upcoming
            if upcoming:
                lines.append(
                    f"Next: {upcoming['prayer']} at {upcoming['at']}"
                    + (f" (in {upcoming['in_minutes']} min)"
                       if upcoming.get("in_minutes") is not None
                       else " (tomorrow)"))
        out["text"] = "\n".join(lines)
        return out

    @registry.register(
        "quran",
        description=(
            "Quran lookup quoted exactly from a named edition "
            "(alquran.cloud keyless rung; reference + edition "
            "attributed, never paraphrased). Plain words: "
            "'quran 2:255', 'Al-Kahf 10', 'surah Ya-Sin', "
            "'search the quran for patience', 'random ayah'. "
            "Actions: ayah (ref surah:ayah[-ayah] or 'Name ayah'), "
            "surah (number or name, opening stretch capped), "
            "search (keyword), random, list (all 114 surahs with "
            "ayah counts, offline). Editions: asad (default), "
            "sahih, pickthall, yusufali, arabic."
        ),
        capability=Capability.NET_OUT,
        needs_brain=False,
        read_only=True,
        parameters={
            "action": "str — ayah|surah|search|random|list",
            "ref": "str — e.g. 2:255 or 36:1-5 or 'Al-Kahf 10'",
            "surah": "str — surah number or name for action=surah",
            "keyword": "str — search word for action=search",
            "edition": "str — asad|sahih|pickthall|yusufali|arabic",
        },
        examples=["quran 2:255", "search the quran for patience",
                  "surah Al-Kahf", "random ayah"],
    )
    def quran(action: str = "ayah", ref: str = "", surah: str = "",
              keyword: str = "", edition: str = "asad",
              **_: Any) -> dict[str, Any]:
        action = (action or "ayah").strip().lower()
        try:
            if action == "list":
                lines = ["📖 The 114 surahs (name — meaning — ayahs):"]
                lines += [f"{i}. {name} — {meaning} — {count}"
                          for i, (name, meaning, count)
                          in enumerate(SURAHS, 1)]
                return {"ok": True, "total_ayahs": TOTAL_AYAHS,
                        "surahs": [{"number": i, "name": name,
                                    "meaning": meaning, "ayahs": count}
                                   for i, (name, meaning, count)
                                   in enumerate(SURAHS, 1)],
                        "text": "\n".join(lines)}
            if action == "ayah":
                if not ref:
                    return {"ok": False,
                            "error": "quran ayah needs ref like 2:255"}
                return quran_ayah(ref, edition)
            if action == "surah":
                number = (int(surah) if str(surah).strip().isdigit()
                          else surah_by_name(surah))
                if number is None:
                    return {"ok": False,
                            "error": f"unknown surah {surah!r}"}
                return quran_surah(number, edition)
            if action == "search":
                return quran_search(keyword or ref, edition)
            if action == "random":
                return quran_ayah(_random_ref(), edition)
        except ValueError as exc:
            return {"ok": False, "error": str(exc), "text": str(exc)}
        except Exception as exc:  # noqa: BLE001 — named, not swallowed
            return {"ok": False,
                    "error": f"quran text rung unreachable: {exc}",
                    "text": "quran text rung unreachable — reference "
                            "validation still works offline via "
                            "action=list"}
        error = (f"unknown quran action {action!r} "
                 "(want ayah|surah|search|random|list)")
        return {"ok": False, "error": error, "text": error}


def _parse_date(text: str) -> date:
    return datetime.strptime(text.strip(), "%Y-%m-%d").date()


def _today(tz_name: str) -> date:
    try:
        return datetime.now(ZoneInfo(tz_name)).date()
    except Exception as exc:
        raise ValueError(f"unknown timezone {tz_name!r}") from exc
