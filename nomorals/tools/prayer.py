"""Prayer-times query composition (wave 95).

One organ over the local solar computation in ``faith`` —
composed the way waves 83-94 composed the other parity
departments: today/date/next/qibla/hijri/methods plus a paged
``calendar`` (any run of days, pages never repeat/skip), a
no-network ``status``/``home`` naming methods, honest
``bad_input`` before any geocode, provenance named (computed
locally, method + angles), plain-words rendering for TG/WA
parity. Coordinates skip geocoding entirely; place names use
the keyless rung, injectable for fixtures.
"""
from __future__ import annotations

from datetime import date, timedelta

PRAYER_QUERY_ACTIONS = ("today", "date", "next", "qibla",
                        "hijri", "methods", "calendar",
                        "status", "home")
#: Must match faith.METHODS keys (asserted in tests) — kept here
#: so bad input is refused before the faith import.
PRAYER_QUERY_METHODS = ("mwl", "isna", "egypt", "makkah",
                        "karachi", "tehran", "jafari", "diyanet",
                        "gulf", "kuwait", "qatar", "singapore",
                        "france", "russia")
_ORDER = ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")
_LABELS = {"fajr": "Fajr", "sunrise": "Sunrise", "dhuhr": "Dhuhr",
           "asr": "Asr", "maghrib": "Maghrib", "isha": "Isha"}


def _err(kind, message, **extra):
    return {"ok": False, "error": message, "error_kind": kind,
            **extra}


def _int(name, value):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer, got {value!r}")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None


def prayer_query(action="today", *, place="", lat=None, lon=None,
                 tz="", on="", method="mwl", asr_factor=1,
                 days=7, limit=7, offset=0, coords_fn=None,
                 today_fn=None):
    """Prayer composition; see module docstring.

    ``calendar`` pages ``days`` consecutive days from ``on``
    (default today in zone) with limit/offset. Bad action,
    method, asr, date, coordinates or paging is ``bad_input``
    before any geocode/fetch; an unknown place is ``not_found``.
    """
    act = (action or "today").strip().lower()
    act = {"times": "today", "week": "calendar",
           "month": "calendar"}.get(act, act)
    if act not in PRAYER_QUERY_ACTIONS:
        return _err("bad_input",
                    f"unknown action {action!r}; actions are "
                    + ", ".join(PRAYER_QUERY_ACTIONS))
    try:
        limit, offset = _int("limit", limit), _int("offset", offset)
        days = _int("days", days)
        asr_factor = _int("asr_factor", asr_factor)
    except ValueError as exc:
        return _err("bad_input", str(exc))
    if limit < 1 or offset < 0 or not 1 <= days <= 366:
        return _err("bad_input",
                    "limit >= 1, offset >= 0, days 1..366")
    limit = min(limit, 31)
    meth = (method or "mwl").strip().lower()
    if meth not in PRAYER_QUERY_METHODS:
        return _err("bad_input",
                    f"unknown method {method!r}; methods are "
                    + ", ".join(PRAYER_QUERY_METHODS))
    if asr_factor not in (1, 2):
        return _err("bad_input",
                    "asr_factor must be 1 (Shafi'i) or 2 (Hanafi)")
    start = None
    if on:
        try:
            start = date.fromisoformat(str(on).strip())
        except ValueError:
            return _err("bad_input",
                        f"date must be YYYY-MM-DD, got {on!r}")
    if act == "date" and start is None:
        return _err("bad_input", "action=date needs on=YYYY-MM-DD")
    if (lat is None) != (lon is None):
        return _err("bad_input", "lat and lon go together")
    if lat is not None:
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            return _err("bad_input", "lat/lon must be numbers")
        if not -90 <= lat <= 90 or not -180 <= lon <= 180:
            return _err("bad_input", "lat -90..90, lon -180..180")

    from nomorals.tools import faith

    if act in ("status", "home", "methods"):
        methods = {k: faith.METHODS[k]["label"]
                   for k in PRAYER_QUERY_METHODS}
        return {"ok": True, "action": act, "method": meth,
                "actions": list(PRAYER_QUERY_ACTIONS),
                "methods": methods,
                "source": "computed locally from solar position "
                          "(no API, no key)",
                "text": ("🕌 Prayer times computed locally — "
                         "today/date/next/qibla/hijri/calendar "
                         "(paged days). Methods: "
                         + ", ".join(f"{k} ({v})"
                                     for k, v in methods.items()))}
    if act == "hijri":
        day = start or (today_fn(tz or "UTC") if today_fn
                        else faith._today(tz or "UTC"))
        hijri = faith.hijri_from_gregorian(day)
        return {"ok": True, "action": act,
                "date": day.isoformat(), "hijri": hijri,
                "text": f"🌙 {day.isoformat()} is "
                        f"{hijri['label']} ({hijri['calendar']})"}
    label = (place or "").strip()
    zone = (tz or "").strip()
    if lat is None:
        if not label:
            return _err("bad_input",
                        "place or lat/lon is required")
        try:
            lat, lon, geo_tz, label = (
                coords_fn or faith._place_coords)(label)
        except ValueError as exc:
            msg = str(exc)
            kind = ("not_found" if "couldn't find" in msg
                    else "upstream")
            return _err(kind, msg)
        zone = zone or geo_tz
    zone = zone or "UTC"
    base = {"action": act, "place": label or f"{lat},{lon}",
            "latitude": lat, "longitude": lon, "timezone": zone,
            "method": meth, "asr_factor": asr_factor}
    if act == "qibla":
        bearing = round(faith.qibla_bearing(lat, lon), 1)
        return {"ok": True, **base, "qibla_degrees": bearing,
                "text": f"🧭 Qibla from {base['place']}: "
                        f"{bearing}° from north"}
    try:
        first = start or (today_fn(zone) if today_fn
                          else faith._today(zone))
    except Exception as exc:  # unknown zone etc.
        return _err("bad_input", str(exc))
    try:
        if act == "calendar":
            total = days
            page_days = [first + timedelta(days=i)
                         for i in range(offset,
                                        min(offset + limit, total))]
            rows = []
            for day in page_days:
                r = faith.compute_prayer_times(
                    lat, lon, day, zone, meth, asr_factor)
                rows.append({"date": day.isoformat(),
                             "hijri": faith.hijri_from_gregorian(day),
                             "times": r["times"],
                             "adjusted": r["adjusted"]})
            lines = [f"🕌 Prayer calendar — {base['place']} · "
                     f"{meth} · {zone} · days "
                     f"{offset + 1}-{offset + len(rows)} of {total}"]
            lines += [f"{r['date']}: " + " · ".join(
                f"{_LABELS[n]} {r['times'][n]}" for n in _ORDER)
                for r in rows]
            return {"ok": True, **base, "days": rows,
                    "count": len(rows), "total": total,
                    "limit": limit, "offset": offset,
                    "has_more": offset + len(rows) < total,
                    "source": "computed locally from solar "
                              "position (no API)",
                    "text": "\n".join(lines)}
        result = faith.compute_prayer_times(
            lat, lon, first, zone, meth, asr_factor)
    except ValueError as exc:
        return _err("bad_input", str(exc), **base)
    hijri = faith.hijri_from_gregorian(first)
    upcoming = faith.next_prayer(result)
    lines = [f"🕌 Prayer times — {base['place']} · "
             f"{first.isoformat()} · {hijri['label']} · "
             f"{result['method_label']} · {zone}"]
    lines += [f"{_LABELS[n]} {result['times'][n]}" for n in _ORDER]
    lines.append(f"Qibla {result['qibla_degrees']}°")
    lines += [f"⚠️ {note}" for note in result["adjusted"]]
    if upcoming:
        lines.append(f"Next: {upcoming['prayer']} at "
                     f"{upcoming['at']}"
                     + (f" (in {upcoming['in_minutes']} min)"
                        if upcoming.get("in_minutes") is not None
                        else " (tomorrow)"))
    return {"ok": True, **base, **result, "hijri": hijri,
            "next": upcoming, "text": "\n".join(lines)}


def format_prayer_query(report):
    """Plain-words rendering for every chat surface."""
    if not report.get("ok"):
        return f"🕌 {report.get('error') or 'prayer failed'}"
    text = str(report.get("text") or "").strip()
    if report.get("has_more"):
        text += "\n…more days available — ask with a higher offset."
    return text or "🕌 Nothing came back for that."
