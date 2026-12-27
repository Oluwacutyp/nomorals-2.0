"""``nm weather`` — weather surfaces.

The CLI door for the wave-85 composition
(``nomorals.agents.weather.weather_query``), answering through
the same honesty contract as chat / HTTP / brain instead of the
raw ``Weather`` facade:

    nm weather [status|home] [--json]
    nm weather now|forecast|alerts [PLACE...]
        [--days N] [--units metric|imperial] [--json]
    nm weather usa [--json]
    nm weather tz [WHEN [FROM_ZONE [TO_ZONE]]] [--json]

No silent default city: a place-less now/forecast/alerts uses
only an explicitly configured ``DEVON_WEATHER_PLACE`` (named in
the answer), otherwise refuses ``bad_input``.  Non-US alerts
name the US-only NWS coverage instead of a false all-clear.
Garbage refuses by field without echoing the value.

Exit codes mirror the cmdline contract: 0 ok, 1 command failed
(upstream / not found), 2 usage (unknown action, extra words,
garbage days/units/zones, composition ``bad_input``).
``--json`` prints the composition payload verbatim on success
and failure alike; the exit code carries the verdict.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

__all__ = ["_cmd_weather"]

_USAGE = (
    "usage: nm weather [status|home] [--json]\n"
    "       nm weather now|alerts [PLACE...] "
    "[--units metric|imperial] [--json]\n"
    "       nm weather forecast [PLACE...] [--days N] "
    "[--units metric|imperial] [--json]\n"
    "       nm weather usa [--json]\n"
    "       nm weather tz [WHEN [FROM_ZONE [TO_ZONE]]] [--json]")
_ACTIONS = ("status", "home", "now", "forecast", "alerts",
            "usa", "tz")
_INT = re.compile(r"^-?\d+$")
_MAX_PLACE = 200


def _usage_error(message: str) -> int:
    print(message, file=sys.stderr)
    return 2


def _bad(field: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input",
            "error": f"bad_input: {field}: {message}",
            "text": f"bad_input: {field}: {message}"}


def _emit(payload: dict[str, Any], as_json: bool,
          text: str | None = None) -> int:
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
    elif payload.get("ok"):
        print(text if text is not None
              else payload.get("text") or "weather:")
    else:
        print(text if text is not None
              else payload.get("text")
              or payload.get("error") or "weather unavailable",
              file=sys.stderr)
    if payload.get("ok"):
        return 0
    return 2 if payload.get("error_kind") == "bad_input" else 1


def _parse_days(raw: Any) -> int | None:
    """Strict console days, or None when garbage / out of range.

    Range refusal is named here as ``bad_input: days`` so a
    99-day forecast never reaches a provider to be clamped.
    """
    if raw is None:
        return 3
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str) and _INT.match(raw.strip()):
        digits = raw.strip().lstrip("-").lstrip("0")
        if len(digits) > 2:
            return None
        value = int(raw.strip())
    else:
        return None
    return value if 1 <= value <= 7 else None


def _zone_known(name: str) -> bool | None:
    """True/False, or None when the tz database itself is absent."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        pass
    try:
        ZoneInfo("UTC")
        return False
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return None


def _cmd_weather(args: argparse.Namespace,
                 context: Any = None) -> int:
    """``nm weather [action] [place...] [--days N]``."""
    raw_action = getattr(args, "weather_action", None) or "status"
    if not isinstance(raw_action, str):
        return _usage_error(_USAGE)
    action = raw_action.strip().lower() or "status"
    rest = getattr(args, "weather_rest", None)
    if rest is None:
        # Legacy namespace shape (pre-composition parser):
        # place / when+from_zone+to_zone single tokens.
        rest = []
        for attr in ("place", "when", "from_zone", "to_zone"):
            value = getattr(args, attr, None)
            if value:
                rest.append(value)
    if not isinstance(rest, (list, tuple)) or \
            not all(isinstance(token, str) for token in rest):
        return _usage_error(_USAGE)
    rest = list(rest)
    as_json = bool(getattr(args, "json", False))
    if action not in _ACTIONS:
        # Never echo the unknown action: it is caller garbage.
        return _usage_error(
            "bad_input: action: unknown weather action\n" + _USAGE)
    days_raw = getattr(args, "days", None)
    units_raw = getattr(args, "units", None)
    if units_raw is not None and not isinstance(units_raw, str):
        payload = _bad("units", "must be metric or imperial")
        return _emit(payload, as_json)
    units = (units_raw or "imperial").strip().lower()
    if units not in ("metric", "imperial"):
        payload = _bad("units", "must be metric or imperial")
        return _emit(payload, as_json)
    days = _parse_days(days_raw)
    if days is None:
        payload = _bad("days",
                       "must be an integer between 1 and 7")
        return _emit(payload, as_json)
    # Flags/words a verb does not take refuse instead of being
    # silently ignored (places/calendar pattern).
    if action in ("status", "home", "usa") and (
            rest or days_raw is not None or units_raw is not None):
        return _usage_error(_USAGE)
    if action in ("now", "alerts") and days_raw is not None:
        return _usage_error(_USAGE)
    if action == "tz" and (days_raw is not None
                           or units_raw is not None):
        return _usage_error(_USAGE)

    from ...agents.weather import (convert_time, format_weather_query,
                                   owner_tz, tz_note, weather_query)

    try:
        if action in ("status", "home"):
            payload = weather_query("status")
            default = os.environ.get(
                "DEVON_WEATHER_PLACE", "").strip()
            payload = {**payload, "action": "status",
                       "default_place": default or None,
                       "default_place_source": (
                           "env DEVON_WEATHER_PLACE" if default
                           else "none configured"),
                       "owner_tz": owner_tz()}
            return _emit(payload, as_json,
                         format_weather_query(payload))
        if action == "usa":
            payload = weather_query("usa")
            return _emit(payload, as_json,
                         format_weather_query(payload))
        if action == "tz":
            return _cmd_tz(rest, as_json, convert_time,
                           owner_tz, tz_note)
        place = " ".join(rest).strip()
        if len(place) > _MAX_PLACE:
            payload = _bad("place", "too long")
            return _emit(payload, as_json)
        default_source = None
        if not place:
            place = os.environ.get(
                "DEVON_WEATHER_PLACE", "").strip()
            if not place:
                payload = _bad(
                    "place",
                    "no place given and no owner weather "
                    "location configured "
                    "(DEVON_WEATHER_PLACE) — name a place; "
                    "there is no silent default city")
                return _emit(payload, as_json)
            default_source = "env DEVON_WEATHER_PLACE"
        payload = weather_query(action, place=place, days=days,
                                units=units)
        if default_source:
            payload = {**payload, "default_place": place,
                       "default_place_source": default_source}
        text = format_weather_query(payload)
        if default_source and payload.get("ok"):
            text += (f"\n(default place from "
                     f"{default_source})")
        return _emit(payload, as_json, text)
    except Exception:  # noqa: BLE001 - console never tracebacks
        print("weather unavailable", file=sys.stderr)
        return 1


def _cmd_tz(rest: list[str], as_json: bool, convert_time: Any,
            owner_tz: Any, tz_note: Any) -> int:
    if not rest:
        zone = owner_tz()
        payload = {"ok": True, "action": "tz", "tz": zone,
                   "text": tz_note(zone)}
        return _emit(payload, as_json)
    # ``tz 2026-12-27 15:00 UTC Europe/London``: a date and a
    # time as two tokens join into one WHEN.
    if len(rest) == 4 and re.match(r"^\d{4}-\d{2}-\d{2}$", rest[0]) \
            and re.match(r"^\d{2}:\d{2}(:\d{2})?$", rest[1]):
        rest = [f"{rest[0]} {rest[1]}", rest[2], rest[3]]
    if len(rest) > 3:
        return _usage_error(_USAGE)
    when = rest[0]
    from_zone = rest[1] if len(rest) > 1 else owner_tz()
    to_zone = rest[2] if len(rest) > 2 else owner_tz()
    warning = None
    for field, zone in (("from_zone", from_zone),
                        ("to_zone", to_zone)):
        known = _zone_known(zone)
        if known is False:
            payload = _bad(field, "not a known IANA timezone")
            return _emit(payload, as_json)
        if known is None:
            warning = ("tz database unavailable — zone offsets "
                       "could not be verified")
    result = convert_time(when, from_zone, to_zone)
    if not result.get("ok"):
        # convert_time echoes WHEN in its error; never relay it.
        payload = _bad(
            "when",
            "could not parse (try 'YYYY-MM-DD HH:MM', "
            "ISO, or unix ts)")
        return _emit(payload, as_json)
    payload = {"action": "tz", **result}
    if warning:
        payload["tz_warning"] = warning
    text = str(payload.get("text") or "")
    if warning:
        text += f"\n({warning})"
    return _emit(payload, as_json, text)
