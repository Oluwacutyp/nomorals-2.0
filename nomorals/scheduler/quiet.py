"""Quiet-hours + firing-time presentation: one home, every surface.

Wave 16 relocation: these helpers lived in the retired legacy
scheduler (``nomorals.scheduler.scheduler``), with a second
quiet-shift copy inside ``migration.py``.  Quiet hours are not a
legacy-only idea — migrated reminders are shifted by them, and any
surface that names a firing time ("today 9:00 AM") needs the same
math — so they get a canonical home here and both consumers import
the one implementation.  The legacy module re-exports the private
names until it is deleted; new code imports from here.

Failure honesty: an unresolvable zone is recorded in the scheduler
failure ledger (``scheduler.quiet_shift_zone`` /
``scheduler.ts_date_zone`` / ``scheduler.fmt_next_zone`` — the site
names the legacy paths used, preserved) and the computation falls
back to server-local time, never silently to UTC.  Callers that
must refuse rather than fall back (migration: a wrong shift moves
a real firing) pass ``bad_zone="none"`` to :func:`quiet_shift`.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any

from .failures import record_failure

__all__ = [
    "fmt_clock",
    "fmt_next",
    "parse_quiet_hours",
    "quiet_shift",
    "ts_date",
]


def parse_quiet_hours(value: Any) -> tuple[str, str] | None:
    """Validate ``quiet_hours`` → (start, end) "HH:MM" strings.

    Accepts ``"HH:MM-HH:MM"`` or a (start, end) pair; ``None``
    stays ``None``.  Raises ValueError on anything else — garbage
    quiet hours refused by name at schedule time, never stored.
    """
    if value is None:
        return None
    if isinstance(value, str):
        parts = [p.strip() for p in value.split("-")]
        if len(parts) != 2:
            raise ValueError(
                f"quiet_hours must be 'HH:MM-HH:MM' or a (start, end) pair, "
                f"got {value!r}")
        start, end = parts
    else:
        try:
            start, end = value
        except (TypeError, ValueError):
            raise ValueError(
                f"quiet_hours must be 'HH:MM-HH:MM' or a (start, end) pair, "
                f"got {value!r}")
        start, end = str(start).strip(), str(end).strip()
    for label, hhmm in (("start", start), ("end", end)):
        if not re.fullmatch(r"\d{1,2}:\d{2}", hhmm):
            raise ValueError(
                f"quiet_hours {label} must be HH:MM, got {hhmm!r}")
        h, m = int(hhmm.split(":")[0]), int(hhmm.split(":")[1])
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError(
                f"quiet_hours {label} out of range: {hhmm!r}")
    return start, end


def _zone(tz: str | None, site: str):
    """Resolve an IANA zone; bad zone → ledger + None (local)."""
    if not tz:
        return None
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(tz)
    except Exception as exc:
        record_failure(site, exc)
        return None


def quiet_shift(now_ts: float, quiet: tuple[str, str] | None,
                tz: str | None, *, bad_zone: str = "fallback",
                ) -> float | None:
    """End-of-window timestamp when ``now_ts`` falls inside quiet hours.

    Returns None when not quiet right now (or when the window is
    malformed / ``bad_zone="none"`` and the zone does not resolve).
    Overnight windows (``23:00``–``07:00``) are handled.  Times are
    wall-clock in ``tz`` (IANA) or server-local when None.
    """
    if not quiet:
        return None
    try:
        start_s, end_s = quiet
        sh, sm = int(start_s.split(":")[0]), int(start_s.split(":")[1])
        eh, em = int(end_s.split(":")[0]), int(end_s.split(":")[1])
        if not (0 <= sh <= 23 and 0 <= eh <= 23
                and 0 <= sm <= 59 and 0 <= em <= 59):
            return None
    except (ValueError, AttributeError, IndexError, TypeError):
        return None
    zone = None
    if tz:
        try:
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(tz)
        except Exception as exc:
            if bad_zone == "none":
                return None
            record_failure("scheduler.quiet_shift_zone", exc)
            zone = None
    now_dt = datetime.fromtimestamp(now_ts, tz=zone)
    start_dt = now_dt.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end_dt = now_dt.replace(hour=eh, minute=em, second=0, microsecond=0)
    if end_dt <= start_dt:
        # overnight window: which side of midnight is "now" on?
        if now_dt >= start_dt:
            end_dt += timedelta(days=1)    # today 23:00 → tomorrow 07:00
        else:
            start_dt -= timedelta(days=1)  # yesterday 23:00 → today 07:00
    if start_dt <= now_dt < end_dt:
        return end_dt.timestamp()
    return None


def ts_date(ts: float, tz: str | None) -> date:
    """Calendar date of a unix timestamp in ``tz`` (or server-local)."""
    zone = _zone(tz, "scheduler.ts_date_zone")
    return datetime.fromtimestamp(ts, tz=zone).date()


def fmt_clock(dt: datetime) -> str:
    """'9:05 AM' — no platform-dependent strftime codes."""
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} " \
        f"{'AM' if dt.hour < 12 else 'PM'}"


def fmt_next(ts: float, tz: str | None = None) -> str:
    """Human firing label: 'today 9:00 AM', 'tomorrow 6:30 PM', …"""
    zone = _zone(tz, "scheduler.fmt_next_zone")
    dt = datetime.fromtimestamp(ts, tz=zone)
    today = datetime.now(tz=zone).date()
    if dt.date() == today:
        day = "today"
    elif dt.date() == today + timedelta(days=1):
        day = "tomorrow"
    elif dt.date() == today - timedelta(days=1):
        day = "yesterday"
    elif dt.date() < today + timedelta(days=7):
        day = dt.strftime("%A")  # "Monday"
    else:
        day = dt.strftime("%b %d")  # "Oct 21"
    return f"{day} {fmt_clock(dt)}"
