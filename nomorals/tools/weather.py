"""The ``weather`` tool: agent-callable weather, alerts, USA situations,
timezone-aware knowledge feed, and tz conversion.

Actions: now | forecast | alerts | usa | feed | tz | convert | status.
Keyless: Open-Meteo + api.weather.gov — no API keys involved at all.

Lane 6b (split, brain door only): now/forecast/alerts/usa/status
delegate to ``agents.weather.weather_query`` — the wave-85 parity
composition the chat and HTTP doors already use — instead of
re-implementing dispatch over the raw organ.  Legacy response shapes
are kept (``place`` stays a label string, ``alerts`` stays a list of
one-liner strings, ``status.sources`` stays a list of strings) with
the composition's honesty fields added alongside (``place_detail``,
``alert_rows``, ``coverage``, ``source_rows``, ``error_kind``).

Honesty contract at this door:
- Garbage refuses structured (``error_kind: bad_input``), never
  launders: ``days=0``/``"abc"``/``True`` do not become 3, a
  non-string action does not crash on ``.strip()``, and unknown
  kwargs are named, not swallowed.
- Alerts for a non-US place name the US-only NWS coverage; they are
  never a false "no active alerts" all-clear.
- No silent defaults: with no place given and no owner weather
  location configured (settings or ``DEVON_WEATHER_PLACE``), the
  tool refuses and asks for a place instead of answering for a
  hardcoded "New York".  A ``tz`` lookup that cannot resolve the
  requested place falls back to the owner zone *labelled as a
  fallback*, never dressed as the requested place's time, and an
  unconfigured owner zone is named as the UTC default.
"""

from __future__ import annotations

import os
from typing import Any

from ..agents.weather import (
    KnowledgeFeed,
    USASituations,
    Weather,
    convert_time,
    fetch_nws_alerts,
    now_in_tz,
    owner_tz,
    tz_abbr,
    tz_note,
    weather_query,
)

_ACTIONS = ("now", "forecast", "alerts", "usa", "feed", "tz",
            "convert", "status")


def _bad(message: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input",
            "error": message, "text": message}


def _echo(value: Any, limit: int = 80) -> str:
    """Bounded repr of caller input for a refusal message.

    Echoing garbage whole is its own bug: a 100k-char action or
    parameter name would be reflected unbounded (twice, via
    ``error`` and ``text``), and ``repr`` of a huge int raises
    ``ValueError`` past the int-string conversion limit.  Short
    values echo exactly as before; long ones name their size.
    """
    if isinstance(value, str):
        if len(value) <= limit:
            return repr(value)
        return (f"{value[:limit]!r}…"
                f" ({len(value)} chars)")
    if isinstance(value, bool) or value is None or \
            isinstance(value, float):
        return repr(value)
    if isinstance(value, int):
        if value.bit_length() <= 64:
            return repr(value)
        return f"<{value.bit_length()}-bit integer>"
    return f"<{type(value).__name__}>"


def _echo_name(name: str, limit: int = 80) -> str:
    """Bounded unquoted echo of one caller-supplied name."""
    if len(name) <= limit:
        return name
    return f"{name[:limit]}… ({len(name)} chars)"


def _echo_names(names: list[str], limit: int = 8) -> str:
    """Bounded join of caller-supplied names for a refusal."""
    shown = [_echo_name(name) for name in names[:limit]]
    if len(names) > limit:
        shown.append(f"… (+{len(names) - limit} more)")
    return ", ".join(shown)


def _settings(registry: Any) -> Any:
    context = getattr(registry, "context", None)
    return getattr(context, "settings", None) if context else None


def _default_place(settings: Any) -> tuple[str | None, str]:
    """(place, source): settings → env → (None, "none configured").

    No hardcoded city: an unconfigured default is reported as such
    so callers refuse/ask instead of silently answering for
    somewhere the owner never chose.
    """
    w = getattr(settings, "weather", None) if settings else None
    loc = getattr(w, "location", None) if w else None
    if isinstance(loc, str) and loc.strip():
        return loc.strip(), "settings weather.location"
    env = os.environ.get("DEVON_WEATHER_PLACE", "")
    if env.strip():
        return env.strip(), "env DEVON_WEATHER_PLACE"
    return None, "none configured"


def _zone_known(name: str) -> bool | None:
    """True if ``name`` resolves, False if it is not a real zone,
    None when the tz database itself is absent (Termux without
    tzdata) and no name can be verified either way."""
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


def _owner_zone(settings: Any) -> tuple[str, str, str | None]:
    """(zone, source, fallback_note) for the owner's zone.

    Mirrors ``agents.weather.owner_tz`` resolution (settings →
    partner → TZ env → UTC) but names where the answer came from,
    and never labels a fallback offset with a zone it is not: a
    configured-but-bogus zone, or a missing tz database, resolves
    to UTC *said out loud*.
    """
    zone = owner_tz(settings)
    source = "default (no owner timezone configured)"
    for obj in (settings, getattr(settings, "partner", None)):
        if obj is None:
            continue
        if any(getattr(obj, attr, None)
               for attr in ("timezone", "tz", "owner_timezone")):
            source = "settings timezone"
            break
    else:
        if os.environ.get("TZ"):
            source = "env TZ"
    if zone == "UTC":
        return zone, source, None
    known = _zone_known(zone)
    if known is True:
        return zone, source, None
    if known is False:
        return "UTC", source, (
            f"configured owner zone {_echo(zone)} is not a "
            "known IANA zone, so UTC is shown instead")
    return "UTC", source, (
        f"tz database unavailable, so UTC is shown instead of "
        f"the configured owner zone {_echo(zone)}")


def _parse_days(days: Any) -> int | None:
    """Exact forecast days 1-7, or None for garbage.

    Accepts an int (not bool), an integral float, or a digit
    string — the shapes a brain caller plausibly sends.  ``0``,
    negatives, >7, fractions, ``None`` and non-numeric strings are
    refused by the caller, never laundered to the default 3.
    """
    if isinstance(days, bool):
        return None
    if isinstance(days, int):
        n = days
    elif isinstance(days, float) and days.is_integer():
        n = int(days)
    elif isinstance(days, str):
        # Length-check before int(): a digit string past the
        # int-string conversion limit (4300 digits) raises
        # ValueError instead of refusing, and isdigit() admits
        # characters int() rejects (e.g. "²").  Valid days are
        # one digit, so after sign/leading zeros anything longer
        # is garbage without ever converting it.
        digits = days.strip()
        if digits.startswith("+"):
            digits = digits[1:]
        if not digits.isdecimal():
            return None
        digits = digits.lstrip("0")
        if len(digits) > 1:
            return None
        n = int(digits) if digits else 0
    else:
        return None
    return n if 1 <= n <= 7 else None


def _us_plausible(detail: dict[str, Any]) -> bool:
    """Mirror of the composition's coverage test, for the legacy
    ``now`` alerts side-fetch."""
    country = str(detail.get("country") or "").lower()
    if country in ("united states", "united states of america", "usa"):
        return True
    if country:
        return False
    try:
        lat = float(detail.get("latitude"))
        lon = float(detail.get("longitude"))
    except (TypeError, ValueError):
        return False
    return -130 <= lon <= -65 and 22 <= lat <= 50


def _alert_line(row: dict[str, Any]) -> str:
    """Legacy one-liner shape, rebuilt from a composition row."""
    when = ""
    if row.get("onset") or row.get("ends"):
        when = f" ({row.get('onset') or '?'} → {row.get('ends') or '?'})"
    areas = f" — {row['areas']}" if row.get("areas") else ""
    return f"⚠️ {row.get('event', 'Weather alert')} " \
           f"[{row.get('severity', 'Unknown')}]{areas}{when}"


def _adapt(report: dict[str, Any], action: str) -> dict[str, Any]:
    """Composition report → legacy tool shape (additive fields)."""
    if not report.get("ok"):
        report.setdefault("text", str(report.get("error") or "no answer"))
        return report
    detail = report.get("place")
    if isinstance(detail, dict):
        report["place_detail"] = detail
        report["place"] = detail.get("label", "")
    if action == "now":
        # Legacy now carried alert one-liners; the composition's
        # now does not fetch alerts.  Side-fetch honestly: non-US
        # names the coverage gap, a down source names itself —
        # neither is dressed as an all-clear.
        label = report.get("place", "")
        if isinstance(detail, dict) and _us_plausible(detail):
            alerts = fetch_nws_alerts(detail.get("latitude"),
                                      detail.get("longitude"))
            if alerts is None:
                report["alerts"] = []
                report["alert_coverage"] = "us-nws"
                report["alerts_note"] = (
                    "alert source unreachable — no alert answer "
                    f"for {label}, which is not an all-clear")
            else:
                report["alerts"] = [a.one_liner() for a in alerts[:5]]
                report["alert_coverage"] = "us-nws"
                if alerts:
                    report["text"] += f"\n{alerts[0].one_liner()}"
                    if len(alerts) > 1:
                        report["text"] += \
                            f" (+{len(alerts) - 1} more alerts)"
        else:
            report["alerts"] = []
            report["alert_coverage"] = "none"
            report["alerts_note"] = (
                "the alert source (weather.gov/NWS) covers the US "
                f"only, so there is no alert answer for {label} — "
                "that is not the same as 'no alerts'")
    if action == "alerts":
        rows = report.get("alerts") or []
        report["alert_rows"] = rows
        lines = [_alert_line(r) for r in rows[:10]]
        report["alerts"] = lines
        if report.get("coverage") == "none":
            pass  # composition text already names US-only coverage
        elif lines:
            detail_txt = ""
            if rows and rows[0].get("instruction"):
                detail_txt = f"\n📋 {rows[0]['instruction'][:300]}"
            report["text"] = (
                f"⚠️ {len(rows)} active alert(s) for "
                f"{report.get('place', '')}:\n"
                + "\n".join(f"• {ln}" for ln in lines) + detail_txt)
        else:
            # US place, source answered: a real all-clear.
            report["text"] = (f"✅ no active NWS alerts for "
                              f"{report.get('place', '')}")
    return report


def register(registry: Any) -> None:
    from ..core.policy import Capability

    @registry.register(
        "weather",
        description=(
            "Weather awareness + timezone-aware knowledge feed (keyless: "
            "Open-Meteo + US National Weather Service). Actions: "
            "now <place> (current conditions + alerts), "
            "forecast <place> [days] (daily outlook), "
            "alerts <place> (NWS severe-weather alerts; coverage is "
            "US-only and non-US answers say so), "
            "usa (national situations overview: alerts + 4-city snapshot), "
            "feed [kinds] (chat-ready briefs: weather-now, today-outlook, "
            "usa-situation, tz-note), "
            "tz [place] (local time + zone info), "
            "convert <time> <from_tz> <to_tz> (e.g. '2026-10-02 15:00' "
            "America/New_York Europe/London), "
            "status (sources + owner tz). "
            "With no place and no owner weather location configured, "
            "name a place — there is no silent default city."
        ),
        capability=Capability.NET_OUT,
        metadata={"schema_handler": {"opaque_reason": "unknown-argument rejection only: extra keys are refused by name, never consumed or forwarded"}},
        parameters={
            "action": "str — now|forecast|alerts|usa|feed|tz|convert|status",
            "place": "str — city name (default: owner's weather location)",
            "days": "int — forecast days 1-7 (default 3)",
            "kinds": "str — comma list for feed (default all)",
            "time": "str — for convert: 'YYYY-MM-DD HH:MM', ISO, or unix ts",
            "from_tz": "str — IANA zone for convert",
            "to_tz": "str — IANA zone for convert",
        },
    )
    def weather(action: str = "now", place: str = "", days: int = 3,
                kinds: str = "", time: str = "", from_tz: str = "",
                to_tz: str = "", **extra: Any) -> dict[str, Any]:
        if extra:
            return _bad("unknown weather parameter(s): "
                        + _echo_names(sorted(extra))
                        + " (want action, place, days, kinds, time, "
                          "from_tz, to_tz)")
        if action is None or action == "":
            action = "now"
        if not isinstance(action, str):
            return _bad(f"action must be a string, got "
                        f"{type(action).__name__}")
        action = action.strip().lower()
        if action not in _ACTIONS:
            return _bad(f"unknown weather action {_echo(action)} "
                        "(want now|forecast|alerts|usa|feed|tz|"
                        "convert|status)")
        for name, value in (("place", place), ("kinds", kinds),
                            ("from_tz", from_tz), ("to_tz", to_tz)):
            if value is not None and not isinstance(value, str):
                return _bad(f"{name} must be a string, got "
                            f"{type(value).__name__}")
        if isinstance(time, bool) or (time is not None and not
                                      isinstance(time, (str, int, float))):
            return _bad(f"time must be a string or unix timestamp, "
                        f"got {type(time).__name__}")
        n_days = _parse_days(days)
        if n_days is None:
            return _bad(f"days must be an integer between 1 and 7, "
                        f"got {_echo(days)}")
        place = (place or "").strip()
        kinds = kinds or ""
        from_tz = (from_tz or "").strip()
        to_tz = (to_tz or "").strip()

        settings = _settings(registry)
        tz_name, tz_source, tz_fallback = _owner_zone(settings)
        default_place, default_source = _default_place(settings)

        if action in ("now", "forecast", "alerts"):
            want_place = place or default_place
            if not want_place:
                return _bad(
                    "no place given and no owner weather location "
                    "configured (settings weather.location or "
                    "DEVON_WEATHER_PLACE) — name a place, e.g. "
                    "place='Lagos'")
            report = weather_query(action, place=want_place,
                                   days=n_days, units="imperial")
            report = _adapt(report, action)
            if not place:
                report["default_place"] = default_place
                report["default_place_source"] = default_source
            return report
        if action == "usa":
            w = Weather(default_place=default_place or "")
            return weather_query(
                "usa",
                usa_fetcher=lambda: USASituations(w).overview())
        if action == "feed":
            want = list(dict.fromkeys(
                k.strip() for k in kinds.split(",") if k.strip()))
            unknown = [k for k in want if k not in KnowledgeFeed.TTL]
            if unknown:
                return _bad("unknown feed kind(s): "
                            + _echo_names(unknown)
                            + " (want " + ", ".join(KnowledgeFeed.TTL)
                            + ")")
            want = want or None
            needs_place = want is None or any(
                k in ("weather-now", "today-outlook") for k in want)
            if needs_place and not default_place:
                return _bad(
                    "feed weather briefs need an owner weather "
                    "location and none is configured (settings "
                    "weather.location or DEVON_WEATHER_PLACE); "
                    "ask for kinds='tz-note' or 'usa-situation', "
                    "or configure a location")
            feed = KnowledgeFeed(
                weather=Weather(default_place=default_place or ""),
                default_place=default_place or "",
                tz_name=tz_name)
            entries = feed.pull(want)
            out: dict[str, Any] = {
                "ok": True, "tz": tz_name, "tz_source": tz_source,
                "default_place": default_place,
                "default_place_source": default_source,
                "entries": [{"kind": e.kind, "title": e.title,
                             "body": e.body, "at": e.at,
                             "tz_abbr": e.tz_abbr} for e in entries],
                "text": "\n\n".join(e.chat_line() for e in entries)}
            if tz_fallback:
                out["tz_fallback"] = tz_fallback
            return out
        if action == "tz":
            if place:
                from ..agents.weather import GeocodeUnavailable, geocode
                try:
                    p = geocode(place)
                except GeocodeUnavailable:
                    p = None
                    reason = ("geocoding unreachable, so "
                              f"{_echo(place)} could not be "
                              "resolved")
                else:
                    reason = (f"no place matching {_echo(place)} "
                              "in the geocoder") \
                        if p is None else ""
                if p is not None and p.timezone \
                        and _zone_known(p.timezone) is True:
                    zone, label = p.timezone, p.label
                    now = now_in_tz(zone)
                    return {"ok": True, "tz": zone,
                            "abbr": tz_abbr(now),
                            "dst": bool(now.dst()),
                            "place": label, "fallback": False,
                            "text": f"🕐 {tz_note(zone)} — {label}"}
                if p is not None and p.timezone \
                        and _zone_known(p.timezone) is None:
                    reason = ("tz database unavailable, so "
                              f"{p.label}'s zone ({p.timezone}) "
                              "could not be verified")
                elif p is not None:
                    reason = (f"{p.label} resolved without a usable "
                              f"timezone ({p.timezone!r})")
                now = now_in_tz(tz_name)
                note = (f"owner-zone fallback: {reason}; this is "
                        f"the owner's time ({tz_name}), NOT "
                        f"{_echo_name(place)}'s local time")
                if tz_fallback:
                    note += f"; {tz_fallback}"
                return {"ok": True, "tz": tz_name,
                        "abbr": tz_abbr(now),
                        "dst": bool(now.dst()),
                        "requested_place": place,
                        "fallback": True, "fallback_reason": reason,
                        "tz_source": tz_source,
                        "text": f"🕐 {tz_note(tz_name)} — {note}"}
            now = now_in_tz(tz_name)
            text = f"🕐 {tz_note(tz_name)}"
            if tz_fallback:
                text += f" — {tz_fallback}"
            elif tz_source.startswith("default"):
                text += (" — UTC default (no owner timezone "
                         "configured)")
            return {"ok": True, "tz": tz_name,
                    "abbr": tz_abbr(now), "dst": bool(now.dst()),
                    "tz_source": tz_source,
                    "fallback": bool(tz_fallback),
                    "text": text}
        if action == "convert":
            if time in (None, "") or not from_tz or not to_tz:
                return _bad("convert needs time, from_tz and to_tz")
            for name, zone in (("from_tz", from_tz), ("to_tz", to_tz)):
                if _zone_known(zone) is False:
                    return _bad(f"{name} {_echo(zone)} is not a "
                                "known IANA timezone")
            out = convert_time(time, from_tz, to_tz)
            if not out.get("ok"):
                out.setdefault("error_kind", "bad_input")
                out.setdefault("text", str(out.get("error") or ""))
            elif _zone_known(from_tz) is None \
                    or _zone_known(to_tz) is None:
                out["tz_warning"] = (
                    "tz database unavailable — zone offsets could "
                    "not be verified and may be UTC fallbacks")
            return out
        # status: composition catalog, legacy strings kept, and the
        # catalog is named as unprobed — listing a source is not
        # evidence it is up.
        report = weather_query("status")
        return {"ok": True,
                "sources": ["Open-Meteo forecast (keyless)",
                            "Open-Meteo geocoding (keyless)",
                            "api.weather.gov alerts (keyless, US)"],
                "source_rows": report.get("sources", []),
                "sources_checked": False,
                "sources_note": ("catalog only — status does not "
                                 "probe sources, so listing is not "
                                 "evidence a source is up"),
                "owner_tz": tz_name, "owner_tz_source": tz_source,
                "default_place": default_place,
                "default_place_source": default_source,
                "feed_kinds": list(KnowledgeFeed.TTL),
                "text": report.get("text", "")}
