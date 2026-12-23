"""Tenant-local clock: day/night windows in the TENANT's timezone.

Wave 26 (builder F).  The competitor screenshot runs office hours
06:00-23:00 WAT and nightlife after dark.  Devon surpasses it by
making the clock a per-tenant setting, never a hardcoded country:
every tenant configures its own IANA timezone and its own day /
night windows (WAT is one preset in :mod:`.config`, nothing more).
Windows may wrap midnight, overlap (both phases live — a 24h city)
or leave a gap (neither — siesta hours).  All arena gating asks
this module; no arena code reads the host clock or a fixed zone.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

__all__ = [
    "parse_hhmm", "valid_timezone", "tzinfo_for", "local_dt",
    "local_date", "in_window", "phase_at", "next_transition",
    "window_label",
]

_HHMM = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def parse_hhmm(value: Any) -> int:
    """Minutes after local midnight for ``"HH:MM"``; raises ValueError."""
    m = _HHMM.match(str(value or "").strip())
    if not m:
        raise ValueError(f"not an HH:MM time: {value!r}")
    return int(m.group(1)) * 60 + int(m.group(2))


def valid_timezone(name: Any) -> bool:
    try:
        ZoneInfo(str(name or "UTC"))
        return True
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return False


def tzinfo_for(name: Any) -> tuple[Any, bool]:
    """(tzinfo, fell_back).  An unknown zone falls back to UTC and
    SAYS so — a tenant silently living on the wrong clock is the
    bug this module exists to kill."""
    try:
        return ZoneInfo(str(name or "UTC")), False
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        return timezone.utc, True


def local_dt(tz_name: Any, ts: float) -> datetime:
    tz, _ = tzinfo_for(tz_name)
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).astimezone(tz)


def local_date(tz_name: Any, ts: float) -> str:
    """Tenant-local calendar date — the exactly-once day bucket for
    check-ins, interest, rent and daily caps."""
    return local_dt(tz_name, ts).strftime("%Y-%m-%d")


def in_window(minutes: int, start: int, end: int) -> bool:
    """Half-open [start, end) in minutes; start == end = all day;
    start > end wraps midnight."""
    if start == end:
        return True
    if start < end:
        return start <= minutes < end
    return minutes >= start or minutes < end


def phase_at(cfg: dict[str, Any], ts: float) -> dict[str, Any]:
    """Phase facts at ``ts`` under a resolved arena config."""
    tz_name = str(cfg.get("timezone") or "UTC")
    tz, fell_back = tzinfo_for(tz_name)
    dt = datetime.fromtimestamp(float(ts), tz=timezone.utc).astimezone(tz)
    minutes = dt.hour * 60 + dt.minute
    day = in_window(minutes, parse_hhmm(cfg["day_window"][0]),
                    parse_hhmm(cfg["day_window"][1]))
    night = in_window(minutes, parse_hhmm(cfg["night_window"][0]),
                      parse_hhmm(cfg["night_window"][1]))
    phases = [p for p, on in (("day", day), ("night", night)) if on]
    return {
        "timezone": tz_name if not fell_back else "UTC",
        "timezone_fallback": fell_back,
        "local_time": dt.strftime("%H:%M"),
        "local_date": dt.strftime("%Y-%m-%d"),
        "weekday": dt.strftime("%A"),
        "is_day": day, "is_night": night, "phases": phases,
        "primary": phases[0] if phases else "closed",
        "day_window": list(cfg["day_window"]),
        "night_window": list(cfg["night_window"]),
        "next_transition_ts": next_transition(cfg, ts),
    }


def next_transition(cfg: dict[str, Any], ts: float) -> float | None:
    """Next epoch second at which the phase set changes (scans the
    four window edges over the next 48 local hours — DST-safe
    because edges are built as local wall times)."""
    tz, _ = tzinfo_for(cfg.get("timezone"))
    now_local = datetime.fromtimestamp(
        float(ts), tz=timezone.utc).astimezone(tz)
    cur = phase_at_minimal(cfg, ts)
    best: float | None = None
    edges = {parse_hhmm(cfg["day_window"][0]),
             parse_hhmm(cfg["day_window"][1]),
             parse_hhmm(cfg["night_window"][0]),
             parse_hhmm(cfg["night_window"][1])}
    for day_off in range(3):
        base = (now_local + timedelta(days=day_off)).date()
        for edge in edges:
            cand = datetime(base.year, base.month, base.day,
                            edge // 60, edge % 60, tzinfo=tz)
            cand_ts = cand.timestamp()
            if cand_ts > ts + 0.5 and \
                    phase_at_minimal(cfg, cand_ts + 1) != cur:
                if best is None or cand_ts < best:
                    best = cand_ts
    return best


def phase_at_minimal(cfg: dict[str, Any], ts: float) -> tuple[bool, bool]:
    dt = local_dt(cfg.get("timezone"), ts)
    minutes = dt.hour * 60 + dt.minute
    return (
        in_window(minutes, parse_hhmm(cfg["day_window"][0]),
                  parse_hhmm(cfg["day_window"][1])),
        in_window(minutes, parse_hhmm(cfg["night_window"][0]),
                  parse_hhmm(cfg["night_window"][1])),
    )


def window_label(cfg: dict[str, Any], which: str) -> str:
    w = cfg["day_window" if which == "day" else "night_window"]
    return f"{w[0]}-{w[1]} {cfg.get('timezone') or 'UTC'}"
