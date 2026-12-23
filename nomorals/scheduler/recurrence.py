"""Calendar-grade recurrence math, shared by both schedulers.

Stdlib only (``datetime`` / ``zoneinfo`` / ``calendar``).  Two engines:

1. **Extended cron** — classic 5-field cron plus the Quartz-flavored
   extras that make cron calendar-capable::

       L    day-of-month → last day of the month
       LW   day-of-month → last weekday (Mon–Fri) of the month
       nW   day-of-month → weekday nearest day *n* (Quartz rule:
            Saturday → Friday before, Sunday → Monday after; the 1st on a
            Saturday moves to Monday the 3rd, month-end Sunday to Friday)
       n#k  day-of-week  → k-th *n* weekday of the month (``5#3`` = 3rd Friday)
       nL   day-of-week  → last *n* weekday of the month (``5L`` = last Friday)
       ?    day-of-month or day-of-week → "no specific value" (like ``*``)

   Everything else is classic cron: ``*``, ``*/n``, ``a-b``, ``a-b/n``,
   ``a,b,c``.  Weekday 0 and 7 both mean Sunday.  Month names
   (``JAN``–``DEC``, full names too) and day names (``MON``–``SUN``)
   work in their fields, in lists, ranges and steps (``JAN-MAR``,
   ``MON-FRI``).  When day-of-month *and*
   day-of-week are both restricted they keep classic cron OR semantics.

   ``next_cron`` / ``prev_cron`` search a full leap-cycle horizon
   (2930 days — the longest possible gap between firings of a
   satisfiable expression is Feb 29 across a non-leap century), so an
   expression that can never match is *proven* impossible and refused
   by name (:class:`CronNeverMatchesError`), and an unknown IANA zone
   is refused by name (:class:`CronTimezoneError`) instead of silently
   scheduling in the wrong zone.  All schedule math is
   timezone-explicit: wall times that never occur (spring-forward gap)
   are skipped; wall times that occur twice (fall-back overlap) fire
   at the first occurrence unless the pivot already sits between the
   two.  The returned instant, localized, always satisfies the spec.

2. **RFC 5545 RRULE** (subset) — the recurrence language of Google
   Calendar and Outlook::

       FREQ=MINUTELY|HOURLY|DAILY|WEEKLY|MONTHLY|YEARLY
       INTERVAL=n  COUNT=n  UNTIL=<date/time>
       BYDAY=MO,TU,2TU,-1FR   (ordinals valid for MONTHLY/YEARLY)
       BYMONTHDAY=1,15,-1     (negative counts back from month end)
       BYMONTH=1,6,12
       BYSETPOS=1,-1          (e.g. last Friday: FREQ=MONTHLY;BYDAY=FR;BYSETPOS=-1)
       WKST=MO                (week start for WEEKLY)

   "every 2nd Tuesday" = ``FREQ=MONTHLY;BYDAY=2TU``.
   "last weekday of the month" = ``FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1``.

One parser truth (wave 15): this module IS the canonical recurrence
parser.  The canonical engine (``nomorals.agents.scheduler``) has no
cron/RRULE parser of its own — it imports :class:`CronSpec`,
:func:`next_cron` and :func:`parse_rrule` from here (its
``parse_schedule_spec`` only splits the spec prefix and delegates the
recurrence body).  ``CronParser`` (the classic component-dict surface, wave 16:
relocated here from the retired legacy scheduler), the unified
view store, the facade and ``storage.queue`` likewise delegate here.  Delegation
therefore runs INTO this module, never out of it: importing the
agents layer from here would be a cycle and would break the L2 pin.
Semantic identity is :meth:`CronSpec.semantic_key` /
:func:`cron_expressions_equivalent` — ``0 9 * * MON`` and
``0 9 * * 1`` are the same schedule even though their preserved
``expression`` strings differ.

Layering: pure math — no imports from anywhere else in nomorals.
The module is pinned at L2 in ``tests/test_layering.py`` (its true
dependency layer: a stdlib-only leaf) so L2 storage shares this one
engine; the rest of the scheduler package is L4.
"""

from __future__ import annotations

import calendar as _calendar
import logging
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_log = logging.getLogger(__name__)

__all__ = [
    "CronParser",
    "CronSpec",
    "CronNeverMatchesError",
    "CronTimezoneError",
    "parse_cron",
    "CRON_ALIASES",
    "cron_matches",
    "next_cron",
    "next_n_cron",
    "inspect_cron",
    "parse_cron_preview_args",
    "render_cron_preview",
    "prev_cron",
    "validate_cron",
    "describe_cron",
    "describe_rrule",
    "parse_natural_schedule",
    "parse_natural_datetime",
    "parse_rrule_set",
    "canonical_cron_expression",
    "cron_expressions_equivalent",
    "canonical_rrule_expression",
    "rrule_expressions_equivalent",
    "RRule",
    "parse_rrule",
    "WEEKDAYS",
]

#: Monday=0 … Sunday=6, the ``datetime.weekday()`` convention.
WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}

#: Fixed UTC reference for zone-independent proofs (validate_cron).
_UTC = UTC

_CRON_RE = re.compile(r"^\s*(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*$")


# ── extended cron ────────────────────────────────────────────────────────────

def _parse_simple_set(field: str, lo: int, hi: int) -> set[int]:
    """Classic cron field → set of ints (``*``, ``*/n``, ``a-b``, ``a-b/n``, ``a,b``)."""
    field = field.strip()
    out: set[int] = set()
    if field in ("*", "?"):
        return set(range(lo, hi + 1))
    for part in field.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        stepped = "/" in part
        if stepped:
            part, step_s = part.split("/", 1)
            try:
                step = int(step_s)
            except ValueError:
                raise ValueError(
                    f"bad cron step {step_s!r} in field {field!r}") from None
            if step < 1:
                raise ValueError(f"bad cron step in {field!r}")
        if part in ("*", "", "?"):
            lo_p, hi_p = lo, hi
        elif "-" in part:
            a_s, b_s = part.split("-", 1)
            try:
                lo_p, hi_p = int(a_s), int(b_s)
            except ValueError:
                raise ValueError(
                    f"bad cron range {part!r} in field {field!r}") from None
        elif stepped:
            # Vixie cron semantics: "a/n" means a..max step n — NOT
            # just {a} (the old reading silently dropped the step).
            try:
                lo_p = int(part)
            except ValueError:
                raise ValueError(
                    f"bad cron value {part!r} in field {field!r}") from None
            hi_p = hi
        else:
            try:
                lo_p = hi_p = int(part)
            except ValueError:
                raise ValueError(
                    f"bad cron value {part!r} in field {field!r}") from None
        if lo_p < lo or hi_p > hi:
            raise ValueError(f"cron value out of range in {field!r}")
        if lo_p <= hi_p:
            seq = list(range(lo_p, hi_p + 1))
        else:
            # Wrap range (FRI-SUN = 5-0, NOV-FEB = 11-2): the sequence
            # runs lo_p..hi then lo..hi_p, step applied along the wrap.
            seq = list(range(lo_p, hi + 1)) + list(range(lo, hi_p + 1))
        out.update(seq[::step])
    if not out:
        raise ValueError(f"empty cron field {field!r}")
    return out


class _DomMatcher:
    """Day-of-month matcher supporting ``L``, ``LW``, ``nW``."""

    def __init__(self, field: str) -> None:
        field = field.strip()
        self.any = field in ("*", "?")
        self.days: set[int] = set()
        self.last_day = False
        self.last_weekday = False
        self.nearest: set[int] = set()  # days with W suffix
        if self.any:
            return
        for part in field.split(","):
            part = part.strip().upper()
            if not part:
                continue
            if part == "L":
                self.last_day = True
            elif part == "LW":
                self.last_weekday = True
            elif part.endswith("W") and part[:-1].isdigit():
                day = int(part[:-1])
                if not 1 <= day <= 31:
                    raise ValueError(f"bad W day in {field!r}")
                self.nearest.add(day)
            elif re.fullmatch(r"[\d*]+(-\d+)?(/\d+)?", part):
                self.days.update(_parse_simple_set(part, 1, 31))
            else:
                raise ValueError(f"bad day-of-month value {part!r} in {field!r}")
        if not (self.days or self.last_day or self.last_weekday or self.nearest):
            raise ValueError(f"empty day-of-month field {field!r}")

    def matches(self, dt: datetime) -> bool:
        if self.any:
            return True
        year, month, day = dt.year, dt.month, dt.day
        if day in self.days:
            return True
        if self.last_day and day == _calendar.monthrange(year, month)[1]:
            return True
        if self.last_weekday and day == _last_weekday_of_month(year, month):
            return True
        if self.nearest and day in _nearest_weekdays(year, month, self.nearest):
            return True
        return False

    @property
    def restricted(self) -> bool:
        return not self.any


#: Day-name → cron weekday number (Sunday=0).
_DOW_NAMES = {"SUN": 0, "MON": 1, "TUE": 2, "WED": 3, "THU": 4, "FRI": 5, "SAT": 6}

#: Month-name → month number. Abbreviations + full names (mirrors
#: ``_MONTH_WORDS`` in the natural-language section, plus SEPT).
#: Named ``_CRON_MONTH_NAMES`` because ``_MONTH_NAMES`` below is the
#: display list (``["", "January", …]``) used by the describers.
_CRON_MONTH_NAMES = {
    "JAN": 1, "JANUARY": 1, "FEB": 2, "FEBRUARY": 2, "MAR": 3,
    "MARCH": 3, "APR": 4, "APRIL": 4, "MAY": 5, "JUN": 6, "JUNE": 6,
    "JUL": 7, "JULY": 7, "AUG": 8, "AUGUST": 8, "SEP": 9, "SEPT": 9,
    "SEPTEMBER": 9, "OCT": 10, "OCTOBER": 10, "NOV": 11,
    "NOVEMBER": 11, "DEC": 12, "DECEMBER": 12,
}


def _month_name_to_num(token: str) -> str:
    """Rewrite month names (JAN, JANUARY, …) to month numbers.

    Longest names first: ``JANUARY`` must be rewritten before ``JAN``
    (and ``SEPT`` before ``SEP``) or the abbreviation's word boundary
    never matches inside the longer name.
    """
    for name in sorted(_CRON_MONTH_NAMES, key=len, reverse=True):
        token = re.sub(rf"\b{name}\b", str(_CRON_MONTH_NAMES[name]), token)
    return token


def _pos_int(val: str, what: str) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        raise ValueError(f"bad {what}={val!r}")
    if n < 1:
        raise ValueError(f"{what} must be >= 1, got {val!r}")
    return n


def _parse_until(val: str) -> datetime:
    """Parse an RRULE UNTIL value (date or datetime, optional Z / offset)."""
    text = val.strip()
    utc = text.endswith("Z")
    if utc:
        text = text[:-1]
    # ISO offset forms: 20261231T000000+02:00 / 2026-12-31T00:00:00-0500
    m = re.match(r"^(.+?)([+-]\d{2}:?\d{2})$", text)
    if m and ("T" in m.group(1) or " " in m.group(1)):
        body, off = m.group(1), m.group(2).replace(":", "")
        for fmt in ("%Y%m%dT%H%M%S", "%Y-%m-%dT%H:%M:%S",
                    "%Y-%m-%d %H:%M:%S", "%Y%m%dT%H%M", "%Y-%m-%dT%H:%M"):
            try:
                parsed = datetime.strptime(body, fmt)
            except ValueError:
                continue
            from datetime import timezone as _tz
            sign = 1 if off[0] == "+" else -1
            delta = timedelta(hours=int(off[1:3]), minutes=int(off[3:5]))
            return parsed.replace(
                tzinfo=_tz(sign * delta))
    for fmt in ("%Y%m%dT%H%M%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S",
                "%Y%m%d", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(text, fmt)
            if utc:
                from datetime import timezone as _tz
                parsed = parsed.replace(tzinfo=UTC)
            return parsed
        except ValueError:
            continue
    raise ValueError(f"bad UNTIL value {val!r}")


def _dow_name_to_num(token: str) -> str:
    """Rewrite day names (MON, TUE, …) to cron weekday numbers."""
    for name, num in _DOW_NAMES.items():
        token = re.sub(rf"\b{name}\b", str(num), token)
    return token


class _DowMatcher:
    """Day-of-week matcher supporting ``n#k`` and ``nL``."""

    def __init__(self, field: str) -> None:
        field = _dow_name_to_num(field.strip().upper())
        self.any = field in ("*", "?")
        self.days: set[int] = set()       # plain weekday numbers (0/7 = Sunday)
        self.nth: dict[int, set[int]] = {}  # weekday -> {k,...} ("5#1,5#3")
        self.last: set[int] = set()       # weekdays with L ("5L")
        if self.any:
            return
        for part in field.split(","):
            part = part.strip().upper()
            if not part:
                continue
            m = re.fullmatch(r"([0-7])#([1-5])", part)
            if m:
                self.nth.setdefault(int(m.group(1)) % 7, set()).add(
                    int(m.group(2)))
                continue
            m = re.fullmatch(r"([0-7])L", part)
            if m:
                self.last.add(int(m.group(1)) % 7)
                continue
            if re.fullmatch(r"[\d*]+(-[0-7])?(/[0-9]+)?", part):
                for v in _parse_simple_set(part, 0, 7):
                    self.days.add(v % 7)
                continue
            raise ValueError(f"bad day-of-week value {part!r} in {field!r}")
        if not (self.days or self.nth or self.last):
            raise ValueError(f"empty day-of-week field {field!r}")

    def matches(self, dt: datetime) -> bool:
        if self.any:
            return True
        py_dow = dt.weekday()          # Monday=0 … Sunday=6
        cron_dow = (py_dow + 1) % 7    # Sunday=0 … Saturday=6
        if cron_dow in self.days:
            return True
        if self.nth and cron_dow in self.nth:
            for k in self.nth[cron_dow]:
                if _nth_weekday_of_month(dt.year, dt.month, cron_dow,
                                         k) == dt.day:
                    return True
        if self.last and cron_dow in self.last:
            if _last_dow_of_month(dt.year, dt.month, cron_dow) == dt.day:
                return True
        return False

    @property
    def restricted(self) -> bool:
        return not self.any


def _last_weekday_of_month(year: int, month: int) -> int:
    """Day number of the last Monday–Friday of the month."""
    last = _calendar.monthrange(year, month)[1]
    dt = datetime(year, month, last)
    while dt.weekday() >= 5:  # Saturday/Sunday → step back
        dt -= timedelta(days=1)
    return dt.day


def _nearest_weekdays(year: int, month: int, days: set[int]) -> set[int]:
    """Quartz ``nW``: weekday nearest each listed day-of-month."""
    last = _calendar.monthrange(year, month)[1]
    out: set[int] = set()
    for day in days:
        if day > last:
            continue
        wd = datetime(year, month, day).weekday()
        if wd < 5:
            out.add(day)
        elif wd == 5:  # Saturday → Friday before…
            out.add(day - 1 if day > 1 else day + 2)
        else:          # Sunday → Monday after…
            out.add(day + 1 if day < last else day - 2)
    return out


def _nth_weekday_of_month(year: int, month: int, cron_dow: int, n: int) -> int | None:
    """Day number of the n-th ``cron_dow`` (Sun=0) in the month, or None."""
    py_dow = (cron_dow + 6) % 7  # back to Monday=0
    first = datetime(year, month, 1)
    delta = (py_dow - first.weekday()) % 7
    day = 1 + delta + (n - 1) * 7
    return day if day <= _calendar.monthrange(year, month)[1] else None


def _last_dow_of_month(year: int, month: int, cron_dow: int) -> int:
    """Day number of the last ``cron_dow`` (Sun=0) in the month."""
    py_dow = (cron_dow + 6) % 7
    last = _calendar.monthrange(year, month)[1]
    dt = datetime(year, month, last)
    while dt.weekday() != py_dow:
        dt -= timedelta(days=1)
    return dt.day


#: Standard crontab nicknames → 5-field expressions.
CRON_ALIASES = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}


class CronSpec:
    """A parsed 5-field extended-cron expression (or @-alias).

    Parsed ONCE — :func:`next_cron` reuses the matchers instead of
    re-parsing the expression on every probed minute (the old code
    re-ran the regex + five field parses per minute probed, which made a
    yearly cron scan ~500k redundant parses).
    """

    def __init__(self, expr: str) -> None:
        expr = CRON_ALIASES.get(expr.strip().lower(), expr)
        m = _CRON_RE.match(expr.strip())
        if not m:
            raise ValueError(f"not a 5-field cron expression: {expr!r}")
        minute_s, hour_s, dom_s, month_s, dow_s = m.groups()
        self.minute = _parse_simple_set(minute_s, 0, 59)
        self.hour = _parse_simple_set(hour_s, 0, 23)
        self.dom = _DomMatcher(dom_s)
        self.month = _parse_simple_set(
            _month_name_to_num(month_s.strip().upper()), 1, 12)
        self.dow = _DowMatcher(dow_s)
        # canonical form: normalized fields joined (extras preserved);
        # month and weekday names stay as written (uppercased), mirroring
        # how dow keeps MON.
        self.expression = (
            f"{minute_s.strip()} {hour_s.strip()} {dom_s.strip().upper()} "
            f"{month_s.strip().upper()} {dow_s.strip().upper()}"
        )

    def semantic_key(self) -> tuple:
        """Hashable identity of the schedule this spec denotes.

        Two expressions with the same key fire at exactly the same
        instants (``MON`` vs ``1``, ``JAN`` vs ``1``, ``@daily`` vs
        ``0 0 * * *``, ``*/15`` vs ``0,15,30,45``).  The dom/dow
        ``restricted`` flags are part of the key: ``*`` (unrestricted)
        and a full explicit range (restricted) differ under classic
        dom/dow OR semantics, so they must not compare equal.
        """
        dom = self.dom
        dow = self.dow
        dom_key = (dom.restricted, frozenset(dom.days), dom.last_day,
                   dom.last_weekday, frozenset(dom.nearest))
        dow_key = (dow.restricted, frozenset(dow.days),
                   frozenset((day, frozenset(ks))
                             for day, ks in dow.nth.items()),
                   frozenset(dow.last))
        # A full explicit range is the unrestricted field in disguise
        # ONLY when the other day field is unrestricted: with both
        # restricted, classic OR semantics make "1-31 + MON" fire
        # daily while "* + MON" fires Mondays, so no normalization
        # may cross that line.
        if not dow.restricted and dom.days == set(range(1, 32)) \
                and not (dom.last_day or dom.last_weekday or dom.nearest):
            dom_key = (False, frozenset(), False, False, frozenset())
        if not dom.restricted and dow.days == set(range(7)) \
                and not (dow.nth or dow.last):
            dow_key = (False, frozenset(), frozenset(), frozenset())
        return (
            frozenset(self.minute), frozenset(self.hour),
            dom_key, frozenset(self.month), dow_key,
        )

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, CronSpec):
            return self.semantic_key() == other.semantic_key()
        if isinstance(other, str):
            try:
                return self.semantic_key() == CronSpec(other).semantic_key()
            except ValueError:
                return False
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self.semantic_key())

    def __repr__(self) -> str:
        return f"CronSpec({self.expression!r})"

    def matches(self, dt: datetime) -> bool:
        """True if ``dt`` (minute precision) matches."""
        if dt.minute not in self.minute:
            return False
        if dt.hour not in self.hour:
            return False
        if dt.month not in self.month:
            return False
        # classic cron semantics: dom AND dow both restricted → OR them;
        # otherwise each restricted field must match.
        if self.dom.restricted and self.dow.restricted:
            return self.dom.matches(dt) or self.dow.matches(dt)
        return self.dom.matches(dt) and self.dow.matches(dt)


def parse_cron(expr: str) -> CronSpec:
    """Parse (and validate) an extended 5-field cron expression."""
    return CronSpec(expr)


def cron_matches(expr: str, dt: datetime) -> bool:
    """True if ``dt`` matches the cron expression (minute precision)."""
    return CronSpec(expr).matches(dt)


def canonical_cron_expression(expr: str) -> str:
    """Preserved-form canonical expression (names kept, alias expanded).

    Raises ValueError on garbage — canonicalization never guesses.
    For schedule identity use :func:`cron_expressions_equivalent`;
    this string is for storage/display, where the owner's ``MON``
    spelling is worth keeping.
    """
    return CronSpec(expr).expression


def cron_expressions_equivalent(a: str, b: str) -> bool:
    """True when two cron expressions denote the same schedule.

    Semantic, not textual (see :meth:`CronSpec.semantic_key`).
    Unparseable input is equivalent to nothing, not even itself —
    a corrupt stored expression must surface as a mismatch, never
    as a silent match.
    """
    try:
        return CronSpec(a).semantic_key() == CronSpec(b).semantic_key()
    except (ValueError, AttributeError):
        return False


def canonical_rrule_expression(text: str) -> str:
    """Canonical RRULE body: ``RRULE:`` stripped, parts sorted/upper.

    Validates by parsing (raises ValueError on garbage).  Part order
    carries no meaning in RFC 5545, so sorting is identity-safe;
    values are uppercased (day names / FREQ are case-insensitive in
    every parser here, UNTIL digits are unaffected).
    """
    body = (text or "").strip()
    if body.upper().startswith("RRULE:"):
        body = body[6:].strip()
    parse_rrule(body, datetime(2024, 1, 1))  # validate eagerly
    parts = [p.strip().upper() for p in body.split(";") if p.strip()]
    return ";".join(sorted(parts))


def rrule_expressions_equivalent(a: str, b: str) -> bool:
    """True when two RRULE bodies canonicalize identically.

    Conservative: ``COUNT``/``UNTIL``/anchor differences are real
    differences and compare unequal.  Unparseable input matches
    nothing.
    """
    try:
        return (canonical_rrule_expression(a)
                == canonical_rrule_expression(b))
    except (ValueError, AttributeError):
        return False


# ── next/prev solver ─────────────────────────────────────────────────────
#
# The search descends field-by-field (month → day → hour/minute sets)
# instead of stepping minute-by-minute, over a horizon of one full
# leap-cycle span: the longest possible gap between two firings of a
# *satisfiable* 5-field cron is Feb 29 across a non-leap century
# (2096-02-29 → 2104-02-29 = 2922 days).  A 2930-day horizon covers
# that with margin, so exhausting the search PROVES the expression can
# never match — the horizon is a proof bound, not a heuristic cap.
_CRON_SEARCH_DAYS = 2930


class CronNeverMatchesError(ValueError):
    """A well-formed cron expression that can never match any instant.

    Raised by :func:`next_cron` / :func:`prev_cron` after the
    exhaustive leap-cycle search (e.g. ``0 0 31 2 *`` — February has
    no 31st).  Distinct from a parse error: the expression is valid,
    the calendar simply contains no day it can fire on.  Subclasses
    ValueError so existing ``except ValueError`` callers keep working.
    """


class CronTimezoneError(ValueError):
    """An IANA timezone name that does not resolve.

    Scheduling never falls back silently to another zone: a typo'd
    zone is refused by name (message mirrors ``unknown timezone: …``)
    instead of the job firing at the wrong wall time.
    """


def _resolve_cron_tz(timezone: str) -> ZoneInfo | None:
    """Resolve an IANA name → ZoneInfo; ``""`` → None (caller's zone).

    Raises :class:`CronTimezoneError` for a non-empty unknown name —
    the previous behaviour silently scheduled in the caller's zone.
    """
    name = (timezone or "").strip()
    if not name:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
        raise CronTimezoneError(f"unknown timezone: {name!r}") from exc


def _cron_day_matches(spec: CronSpec, probe: datetime) -> bool:
    """Day-level match for the calendar date of ``probe``.

    Same dom/dow combination rule as :meth:`CronSpec.matches` (both
    restricted → OR; otherwise each restricted field must match).
    """
    if spec.dom.restricted and spec.dow.restricted:
        return spec.dom.matches(probe) or spec.dow.matches(probe)
    return spec.dom.matches(probe) and spec.dow.matches(probe)


def _wall_occurrences(day: Any, hour: int, minute: int,
                      frame: Any) -> list[datetime]:
    """Every real instant whose wall time in ``frame`` is day@hour:minute.

    Chronological, de-duplicated.  Empty when the wall time never
    occurs (spring-forward gap); two entries inside a fall-back
    overlap (fold 0, then fold 1).  A candidate counts only when the
    round trip instant → wall lands back on the requested wall fields,
    so gap phantoms (whose ``timestamp()`` would point at a *different*
    wall time that does not match the expression) are excluded.  With
    ``frame=None`` (naive footing) the single naive candidate stands.
    """
    naive = datetime(day.year, day.month, day.day, hour, minute)
    if frame is None:
        return [naive]
    out: list[datetime] = []
    seen: set[float] = set()
    for fold in (0, 1):
        cand = naive.replace(tzinfo=frame, fold=fold)
        ts = cand.timestamp()
        if ts in seen:
            continue
        back = datetime.fromtimestamp(ts, frame)
        if (back.year, back.month, back.day, back.hour, back.minute) != (
                day.year, day.month, day.day, hour, minute):
            continue  # gap phantom: this wall time never happens
        seen.add(ts)
        out.append(cand)
    return out


def _cron_search(spec: CronSpec, pivot: datetime, tz: ZoneInfo | None,
                 *, forward: bool) -> float | None:
    """Field-driven search for the firing nearest ``pivot``.

    ``forward=True`` → the first firing strictly after ``pivot``;
    ``False`` → the last firing strictly before it.  Returns a unix
    timestamp, or None when the exhaustive leap-cycle horizon holds no
    firing (proof the expression can never match).  The frame is
    timezone-explicit: ``tz`` when given, else ``pivot``'s own zone
    (naive pivots stay naive — the caller's footing, as before).

    DST semantics, pinned: wall times that never occur (gap) are
    skipped — the firing does not happen that day; wall times that
    occur twice (overlap) fire at the first occurrence, unless the
    pivot already sits between the two occurrences, in which case the
    second is the next firing.  Invariant: the returned instant,
    localized to the frame, satisfies :meth:`CronSpec.matches`.
    """
    frame = tz if tz is not None else pivot.tzinfo
    local = pivot.astimezone(frame) if frame is not None else pivot
    # Aware candidates are compared as INSTANTS (timestamps): comparing
    # two aware datetimes that share a tzinfo object compares wall
    # fields instead (documented CPython behaviour), which inside a
    # fall-back overlap would rank the first 01:30 before a pivot of
    # 01:15 fold=1 — i.e. return a firing in the past.  Naive
    # candidates (frame=None) compare as wall times, as before.
    aware = frame is not None
    pivot_ts = pivot.timestamp() if aware else None
    start_day = local.date()
    step = 1 if forward else -1
    for offset in range(_CRON_SEARCH_DAYS + 1):
        day = start_day + timedelta(days=step * offset)
        if day.month not in spec.month:
            continue
        probe = datetime(day.year, day.month, day.day, 12, 0,
                         tzinfo=frame)
        if not _cron_day_matches(spec, probe):
            continue
        cands: list[datetime] = []
        for hour in sorted(spec.hour):
            for minute in sorted(spec.minute):
                cands.extend(_wall_occurrences(day, hour, minute, frame))
        if aware:
            cands.sort(key=lambda c: (c.timestamp(), c.fold))
        else:
            cands.sort()
        if not forward:
            cands.reverse()
        for cand in cands:
            if aware:
                ts = cand.timestamp()
                if forward and not ts > pivot_ts:
                    continue
                if not forward and not ts < pivot_ts:
                    continue
            else:
                if forward and not cand > local:
                    continue
                if not forward and not cand < local:
                    continue
            if spec.matches(cand):
                return cand.timestamp()
    return None


def next_cron(expr: str, after: datetime, timezone: str = "") -> float:
    """Next firing strictly after ``after`` matching the cron expression.

    ``timezone`` is an IANA name — the search runs on that zone's wall
    clock (DST semantics in :func:`_cron_search`); an unknown name
    raises :class:`CronTimezoneError` rather than silently using
    another zone.  Raises :class:`CronNeverMatchesError` when the
    expression can never match (e.g. ``0 0 31 2 *``).  Returns a unix
    timestamp.
    """
    spec = CronSpec(expr)  # parsed once; raises ValueError on garbage
    tz = _resolve_cron_tz(timezone)
    found = _cron_search(spec, after, tz, forward=True)
    if found is None:
        raise CronNeverMatchesError(
            f"cron expression can never match (no matching day in a "
            f"full leap cycle): {expr!r}")
    return found


def next_n_cron(expr: str, after: datetime, n: int,
                timezone: str = "") -> list[float]:
    """Next ``n`` firings strictly after ``after`` matching the cron.

    Chains :func:`next_cron` (each firing is the next search's pivot,
    so every returned instant satisfies the spec). ``n <= 0`` → ``[]``.
    ``n`` is capped at 100 — a preview list, not an unbounded stream;
    larger asks raise ValueError. Raises ValueError on garbage,
    :class:`CronTimezoneError` on an unknown zone,
    :class:`CronNeverMatchesError` when the expression can never match.
    Returns unix timestamps, strictly increasing.
    """
    if n <= 0:
        return []
    if n > 100:
        raise ValueError(f"next_n_cron caps at 100 firings, got {n}")
    zone = _resolve_cron_tz(timezone)
    out: list[float] = []
    pivot = after
    for _ in range(n):
        found = next_cron(expr, pivot, timezone)
        out.append(found)
        pivot = (datetime.fromtimestamp(found, tz=zone) if zone is not None
                 else datetime.fromtimestamp(found))
    return out


def inspect_cron(expr: str, *, after: datetime | None = None, n: int = 3,
                 timezone: str = "") -> dict[str, Any]:
    """Validate + describe + preview a cron expression, in one call.

    The inspection surface (``/schedule cron``, ``nm schedule cron``)
    calls this so the parse / proof / preview logic lives in the
    engine, not in two surface handlers. Returns ``{"expression":
    canonical, "description": plain words, "timezone": resolved zone
    name or "", "next": [unix timestamps]}``. ``n`` must be 1..10.
    Raises ValueError on garbage, :class:`CronTimezoneError` on an
    unknown zone, :class:`CronNeverMatchesError` when the expression
    can never match.
    """
    if not 1 <= n <= 10:
        raise ValueError(f"preview count must be 1..10, got {n}")
    spec = validate_cron(expr, timezone)
    base = after if after is not None else datetime.now()
    return {
        "expression": spec.expression,
        "description": describe_cron(expr),
        "timezone": (timezone or "").strip(),
        "next": next_n_cron(expr, base, n, timezone),
    }


def parse_cron_preview_args(words: list[str]) -> tuple[str, str, int]:
    """Shared argument grammar for the cron inspection surfaces.

    ``words`` = the words after the ``cron`` verb — ``/schedule cron …``
    and ``nm schedule cron …`` both feed their word list here, so the
    two surfaces can never drift apart. The first five words are the
    expression; the rest are option pairs: ``tz <IANA>`` (also
    ``--tz``) and ``n <1..10>`` (also ``--n``). Returns
    ``(expression, timezone, n)``. Raises ValueError with a usage hint
    on bad input.
    """
    if words and words[0].strip().lower() in CRON_ALIASES:
        expr = words[0].strip().lower()
        rest = words[1:]
    elif len(words) < 5:
        raise ValueError(
            "need a 5-field cron expression — e.g. cron 0 9 * JAN MON")
    else:
        expr = " ".join(words[:5])
        rest = words[5:]
    timezone = ""
    n = 3
    i = 0
    while i < len(rest):
        key = rest[i].lower().lstrip("-")
        if key == "tz" and i + 1 < len(rest):
            timezone = rest[i + 1]
            i += 2
        elif key == "n" and i + 1 < len(rest):
            try:
                n = int(rest[i + 1])
            except ValueError:
                raise ValueError(
                    f"n must be a number 1..10, got {rest[i + 1]!r}"
                    ) from None
            if not 1 <= n <= 10:
                raise ValueError(f"n must be 1..10, got {n}")
            i += 2
        else:
            raise ValueError(
                f"unknown option {rest[i]!r} — options: tz <IANA> n <1..10>")
    return expr, timezone, n


def render_cron_preview(result: dict[str, Any]) -> str:
    """Render an :func:`inspect_cron` result as plain lines.

    ``cron <canonical expression>`` / the plain-words description /
    the next firings (in the requested zone when given, else local
    time). Both inspection surfaces print exactly this.
    """
    zone = result["timezone"]
    frame = ZoneInfo(zone) if zone else None
    stamps = []
    for ts in result["next"]:
        dt = (datetime.fromtimestamp(ts, tz=frame) if frame is not None
              else datetime.fromtimestamp(ts))
        stamps.append(dt.strftime("%Y-%m-%d %H:%M"))
    label = zone if zone else "local time"
    return "\n".join([
        f"cron {result['expression']}",
        result["description"],
        f"next ({label}): " + ", ".join(stamps),
    ])


def validate_cron(expr: str, timezone: str = "") -> CronSpec:
    """Parse + prove a cron expression is schedulable in ``timezone``.

    Schedule-time surfaces call this so an unschedulable expression is
    refused by name when the job is created — never silently stored
    dead.  Raises ValueError on garbage, :class:`CronTimezoneError` on
    an unknown zone, :class:`CronNeverMatchesError` when no instant
    can ever match.  Returns the parsed :class:`CronSpec`.
    """
    spec = CronSpec(expr)
    tz = _resolve_cron_tz(timezone)
    pivot = datetime(2024, 1, 1, tzinfo=_UTC)
    if _cron_search(spec, pivot, tz, forward=True) is None:
        raise CronNeverMatchesError(
            f"cron expression can never match (no matching day in a "
            f"full leap cycle): {expr!r}")
    return spec


# ── RFC 5545 RRULE (subset) ────────────────────────────────────────────────

_FREQS = ("MINUTELY", "HOURLY", "DAILY", "WEEKLY", "MONTHLY", "YEARLY")
_RRULE_PART = re.compile(r"^([A-Z]+)=([^;]+)$")


def _is_plain_cron_field(field: str) -> bool:
    """True when a cron field uses only classic syntax (set-expressible)."""
    return not re.search(r"[LW#?]", field.upper())


class CronParser:
    """Parse cron expressions — calendar-grade component dicts.

    Classic 5-field cron (minute hour day_of_month month day_of_week)
    plus the extended fields from this module: ``L`` / ``LW`` / ``nW``
    in day-of-month, ``n#k`` / ``nL`` in day-of-week, ``?``, day names
    (``MON-FRI``) and month names (``JAN-MAR``, full names too).

    Wave 16: relocated verbatim from the retired legacy scheduler
    (``nomorals.scheduler.scheduler``) so the surface survives that
    module's deletion; parsing/validation/next-fire were already
    delegated to :class:`CronSpec` / :func:`next_cron` here, so this
    is a shim move, not a second parser.

    Examples:
        "0 9 * * *"        - 9am every day
        "0 9 * * MON-FRI"  - 9am weekdays
        "0 9 * JAN *"      - 9am every day in January
        "*/15 * * * *"     - Every 15 minutes
        "0 9 L * *"        - 9am on the last day of each month
        "0 9 * * 5#3"      - 9am on the 3rd Friday of each month
    """

    DAY_NAMES = {
        "SUN": 0, "MON": 1, "TUE": 2, "WED": 3,
        "THU": 4, "FRI": 5, "SAT": 6,
    }

    #: Month names → month number (abbreviations + full names).
    MONTH_NAMES = {
        "JAN": 1, "JANUARY": 1, "FEB": 2, "FEBRUARY": 2, "MAR": 3,
        "MARCH": 3, "APR": 4, "APRIL": 4, "MAY": 5, "JUN": 6, "JUNE": 6,
        "JUL": 7, "JULY": 7, "AUG": 8, "AUGUST": 8, "SEP": 9, "SEPT": 9,
        "SEPTEMBER": 9, "OCT": 10, "OCTOBER": 10, "NOV": 11,
        "NOVEMBER": 11, "DEC": 12, "DECEMBER": 12,
    }

    @classmethod
    def parse(cls, expr: str) -> dict[str, Any]:
        """Parse (and validate) a cron expression.

        Returns the classic component dict (``minute``/``hour``/
        ``day_of_month``/``month``/``day_of_week``); extended day fields
        that can't be expressed as sets come back as their original
        string, and ``spec`` always holds the parsed
        :class:`CronSpec`.  Raises ValueError on garbage.
        """
        spec = CronSpec(expr)  # validates eagerly
        out: dict[str, Any] = {"spec": spec}
        minute_s, hour_s, dom_s, month_s, dow_s = (
            p.strip() for p in spec.expression.split())
        out["minute"] = cls._parse_field(minute_s, 0, 59)
        out["hour"] = cls._parse_field(hour_s, 0, 23)
        out["month"] = cls._parse_field(
            cls._resolve_month_names(month_s), 1, 12)
        out["day_of_month"] = (cls._parse_field(dom_s, 1, 31)
                               if _is_plain_cron_field(dom_s) else dom_s)
        out["day_of_week"] = (cls._parse_day_field(dow_s)
                              if _is_plain_cron_field(dow_s) else dow_s)
        return out

    @classmethod
    def _parse_field(cls, field: str, min_val: int, max_val: int) -> set[int]:
        """Parse a classic cron field, including wrap ranges
        (``FRI-SUN``, ``NOV-FEB``), stepped ranges and lists."""
        out: set[int] = set()
        for part in str(field).split(","):
            part = part.strip()
            if not part:
                continue
            step = 1
            if "/" in part:
                part, step_s = part.split("/", 1)
                step = max(1, int(step_s))
            if part in ("*", "?"):
                seq = list(range(min_val, max_val + 1))
            elif "-" in part:
                a, b = part.split("-", 1)
                lo = int(cls._resolve_day_name(a.strip()))
                hi = int(cls._resolve_day_name(b.strip()))
                if lo <= hi:
                    seq = list(range(lo, hi + 1))
                else:  # wrap: FRI-SUN, NOV-FEB
                    seq = (list(range(lo, max_val + 1))
                           + list(range(min_val, hi + 1)))
            else:
                seq = [int(cls._resolve_day_name(part))]
            out.update(seq[::step])
        return out

    @classmethod
    def _resolve_day_name(cls, token: str) -> str:
        token = token.upper()
        return str(cls.DAY_NAMES[token]) if token in cls.DAY_NAMES else token

    @classmethod
    def _resolve_month_names(cls, field: str) -> str:
        """Rewrite month names (JAN, JANUARY, …) to numbers.

        Longest names first: ``JANUARY`` must be rewritten before
        ``JAN`` (and ``SEPT`` before ``SEP``) or the abbreviation's
        word boundary never matches inside the longer name.
        """
        field = field.upper()
        for name in sorted(cls.MONTH_NAMES, key=len, reverse=True):
            field = re.sub(rf"\b{name}\b", str(cls.MONTH_NAMES[name]),
                           field)
        return field

    @classmethod
    def _parse_day_field(cls, field: str) -> set[int]:
        """Parse day of week field (supports names)."""
        if field == "*":
            return set(range(7))
        for name, num in cls.DAY_NAMES.items():
            field = field.replace(name, str(num))
        return cls._parse_field(field, 0, 6)

    @classmethod
    def next_run(cls, expr: str, after: float | None = None,
                 tz: str | None = None) -> float:
        """Next run time for a cron expression, strictly after ``after``.

        ``tz`` is an optional IANA timezone name — the wall-clock math
        runs in that zone (DST-safe).  Without it, server-local time.
        """
        after = after if after is not None else time.time()
        return next_cron(expr, datetime.fromtimestamp(after), tz or "")

@dataclass
class RRule:
    """A parsed RFC 5545 recurrence rule (practical subset).

    ``dtstart`` anchors the series (time-of-day for DAILY and coarser,
    exact instant for MINUTELY/HOURLY).  :meth:`after` returns the next
    occurrence strictly after a datetime, or None when the series is
    exhausted (COUNT reached / UNTIL passed / search cap hit).
    """

    freq: str
    dtstart: datetime
    interval: int = 1
    count: int | None = None
    until: datetime | None = None
    byday: list[tuple[int | None, int]] = field(default_factory=list)
    bymonthday: list[int] = field(default_factory=list)
    bymonth: list[int] = field(default_factory=list)
    bysetpos: list[int] = field(default_factory=list)
    wkst: int = 0  # Monday
    #: Datetimes excluded even when the rule matches them (dateutil
    #: ``rruleset.exdate`` semantics — "delete this instance", the Google
    #: Calendar model).
    exdates: tuple[datetime, ...] = ()
    #: Extra datetimes merged into the stream in order (dateutil
    #: ``rruleset.rdate`` semantics — one-off additions to a series).
    rdates: tuple[datetime, ...] = ()
    #: Monthly/yearly day-of-month overflow: ``clamp`` (default,
    #: historical — Jan 31 → Feb 28) or ``skip`` (RFC 5545 — months
    #: without that day simply have no firing).
    month_end: str = "clamp"
    #: Bounded search: no occurrence within this many years of the
    #: pivot (or of the previous occurrence) ends the search with
    #: None instead of looping forever on a never-matching rule.
    #: 0 = unbounded (caller accepts the risk).
    search_horizon_years: float = 10.0
    #: Hard cap on periods scanned per search (0 = horizon only).
    search_max_periods: int = 0

    # ── parsing ──
    @classmethod
    def parse(cls, text: str, dtstart: datetime | None = None, *,
              month_end: str = "clamp",
              search_horizon_years: float = 10.0,
              search_max_periods: int = 0) -> RRule:
        """Parse ``FREQ=...;INTERVAL=...`` → RRule.  Raises ValueError.

        ``month_end``: ``clamp`` (default) | ``skip`` for Jan-31-style
        monthly anchors.  ``search_horizon_years`` /
        ``search_max_periods`` bound the never-matching search.
        """
        if month_end not in ("clamp", "skip"):
            raise ValueError(
                f"month_end must be 'clamp' or 'skip', got {month_end!r}")
        text = (text or "").strip()
        if not text:
            raise ValueError("empty RRULE")
        # tolerate a leading "RRULE:" (iCalendar property form)
        if text.upper().startswith("RRULE:"):
            text = text[6:]
        kwargs: dict[str, Any] = {}
        byday: list[tuple[int | None, int]] = []
        bymonthday: list[int] = []
        bymonth: list[int] = []
        bysetpos: list[int] = []
        wkst = 0
        for raw in text.split(";"):
            raw = raw.strip()
            if not raw:
                continue
            m = _RRULE_PART.match(raw.upper())
            if not m:
                raise ValueError(f"bad RRULE part: {raw!r}")
            key, val = m.group(1), m.group(2)
            if key == "FREQ":
                if val not in _FREQS:
                    raise ValueError(f"unsupported FREQ={val!r}")
                kwargs["freq"] = val
            elif key == "INTERVAL":
                kwargs["interval"] = _pos_int(val, "INTERVAL")
            elif key == "COUNT":
                kwargs["count"] = _pos_int(val, "COUNT")
            elif key == "UNTIL":
                kwargs["until"] = _parse_until(val)
            elif key == "BYDAY":
                for tok in val.split(","):
                    tok = tok.strip()
                    dm = re.fullmatch(r"([+-]?\d+)?([A-Z]{2})", tok)
                    if not dm or dm.group(2) not in WEEKDAYS:
                        raise ValueError(f"bad BYDAY token {tok!r}")
                    ordinal = int(dm.group(1)) if dm.group(1) else None
                    if ordinal is not None and not -53 <= ordinal <= 53:
                        raise ValueError(f"BYDAY ordinal out of range: {tok!r}")
                    byday.append((ordinal, WEEKDAYS[dm.group(2)]))
            elif key == "BYMONTHDAY":
                for tok in val.split(","):
                    day = int(tok.strip())
                    if day == 0 or not -31 <= day <= 31:
                        raise ValueError(f"bad BYMONTHDAY value {tok!r}")
                    bymonthday.append(day)
            elif key == "BYMONTH":
                for tok in val.split(","):
                    month = int(tok.strip())
                    if not 1 <= month <= 12:
                        raise ValueError(f"bad BYMONTH value {tok!r}")
                    bymonth.append(month)
            elif key == "BYSETPOS":
                for tok in val.split(","):
                    pos = int(tok.strip())
                    if pos == 0 or not -366 <= pos <= 366:
                        raise ValueError(f"bad BYSETPOS value {tok!r}")
                    bysetpos.append(pos)
            elif key == "WKST":
                if val not in WEEKDAYS:
                    raise ValueError(f"bad WKST={val!r}")
                wkst = WEEKDAYS[val]
            else:
                raise ValueError(f"unsupported RRULE part: {key}")
        if "freq" not in kwargs:
            raise ValueError("RRULE needs FREQ")
        if kwargs["freq"] in ("MINUTELY", "HOURLY") and (
                byday or bymonthday or bymonth or bysetpos):
            raise ValueError("BYDAY/BYMONTHDAY/BYMONTH/BYSETPOS need "
                             "DAILY or coarser FREQ")
        if kwargs["freq"] in ("MINUTELY", "HOURLY", "DAILY", "WEEKLY"):
            if any(o is not None for o, _ in byday):
                raise ValueError("BYDAY ordinals (2TU, -1FR) need "
                                 "MONTHLY or YEARLY FREQ")
        dtstart = dtstart or datetime.now()
        until = kwargs.get("until")
        if until is not None:
            # naive and aware must not meet in comparisons: put UNTIL on
            # the same footing as dtstart.
            if until.tzinfo is not None and dtstart.tzinfo is not None:
                # Same instant, dtstart's zone — NOT a wall-time relabel
                # (UNTIL=...Z with a New York dtstart used to shift by
                # the zone offset).
                until = until.astimezone(dtstart.tzinfo)
            elif until.tzinfo is not None:
                # Aware UNTIL, naive dtstart: the instant in local
                # wall time, then naive like dtstart.
                until = until.astimezone().replace(tzinfo=None)
            elif dtstart.tzinfo is not None:
                until = until.replace(tzinfo=dtstart.tzinfo)
            kwargs["until"] = until
        return cls(
            dtstart=dtstart,
            byday=byday, bymonthday=bymonthday, bymonth=bymonth,
            bysetpos=bysetpos, wkst=wkst, month_end=month_end,
            search_horizon_years=float(search_horizon_years),
            search_max_periods=int(search_max_periods), **kwargs,
        )

    # ── occurrence generation ──
    def _day_ok(self, day: datetime) -> bool:
        """BYMONTH / BYMONTHDAY / BYDAY filters for one calendar day."""
        if self.bymonth and day.month not in self.bymonth:
            return False
        if self.bymonthday:
            last = _calendar.monthrange(day.year, day.month)[1]
            wanted = {d if d > 0 else last + 1 + d for d in self.bymonthday}
            if day.day not in wanted:
                return False
        if self.byday:
            # plain weekday tokens and ordinal tokens UNION (RFC 5545)
            plains = {wd for o, wd in self.byday if o is None}
            ords = [(o, wd) for o, wd in self.byday if o is not None]
            if plains and day.weekday() in plains:
                return True
            for ordinal, wd in ords:
                if wd != day.weekday():
                    continue
                if ordinal > 0:
                    hit = _nth_weekday_of_month(
                        day.year, day.month, (wd + 1) % 7,
                        ordinal) == day.day
                else:
                    hit = self._neg_ordinal_day(
                        day.year, day.month, wd, ordinal) == day.day
                if hit:
                    return True
            return False
        return True

    @staticmethod
    def _neg_ordinal_day(year: int, month: int, wd: int, ordinal: int) -> int | None:
        """Day number of the -ordinal-th ``wd`` (Mon=0) from month end."""
        last = _calendar.monthrange(year, month)[1]
        dt = datetime(year, month, last)
        while dt.weekday() != wd:
            dt -= timedelta(days=1)
        dt -= timedelta(days=7 * (-ordinal - 1))
        return dt.day if dt.month == month else None

    def _period_anchor0(self) -> datetime:
        """Anchor datetime of period 0 (the period containing dtstart).

        MINUTELY/HOURLY keep dtstart's finer components (RFC 5545:
        components not named by a BYxxx rule come from DTSTART — an
        HOURLY rule anchored 09:30 fires 10:30, 11:30, …, not on the
        hour; the old code truncated to :00).
        """
        if self.freq == "MINUTELY":
            return self.dtstart
        if self.freq == "HOURLY":
            return self.dtstart.replace(second=self.dtstart.second,
                                        microsecond=self.dtstart.microsecond)
        if self.freq == "DAILY":
            return self.dtstart.replace(hour=0, minute=0, second=0,
                                        microsecond=0)
        if self.freq == "WEEKLY":
            base = self.dtstart.replace(hour=0, minute=0, second=0,
                                        microsecond=0)
            delta = (base.weekday() - self.wkst) % 7
            return base - timedelta(days=delta)
        if self.freq == "MONTHLY":
            return self.dtstart.replace(day=1, hour=0, minute=0,
                                        second=0, microsecond=0)
        return self.dtstart.replace(month=1, day=1, hour=0, minute=0,
                                    second=0, microsecond=0)

    def _period_anchor(self, k: int) -> datetime:
        """Anchor of period ``k`` (k >= 0), arithmetic — no walking."""
        step = self.interval * k
        a0 = self._period_anchor0()
        if self.freq == "MINUTELY":
            return a0 + timedelta(minutes=step)
        if self.freq == "HOURLY":
            return a0 + timedelta(hours=step)
        if self.freq == "DAILY":
            return a0 + timedelta(days=step)
        if self.freq == "WEEKLY":
            return a0 + timedelta(weeks=step)
        if self.freq == "MONTHLY":
            total = (a0.year * 12 + (a0.month - 1)) + step
            return a0.replace(year=total // 12, month=total % 12 + 1)
        return a0.replace(year=a0.year + step)

    def _period_index_near(self, when: datetime) -> int:
        """Period index at/just before ``when`` (arithmetic skip-ahead).

        This is what makes an old anchor cheap: a MINUTELY rule
        anchored years ago used to walk every minute from DTSTART
        (and hit the occurrences() limit ~69 days in, returning
        nothing).  One period of slack is subtracted so candidates
        straddling the boundary are never skipped.
        """
        a0 = self._period_anchor0()
        if when <= a0:
            return 0
        if self.freq in ("MINUTELY", "HOURLY", "DAILY", "WEEKLY"):
            unit = {"MINUTELY": timedelta(minutes=self.interval),
                    "HOURLY": timedelta(hours=self.interval),
                    "DAILY": timedelta(days=self.interval),
                    "WEEKLY": timedelta(weeks=self.interval)}[self.freq]
            # Aware subtraction is instant arithmetic; wall-clock
            # periods across DST differ by at most an hour, absorbed
            # by the slack period below (two for sub-daily rules).
            k = int((when - a0) / unit)
            return max(0, k - (2 if self.freq in ("MINUTELY", "HOURLY")
                               else 1))
        if self.freq == "MONTHLY":
            months = (when.year - a0.year) * 12 + (when.month - a0.month)
            return max(0, months // self.interval - 1)
        return max(0, (when.year - a0.year) // self.interval - 1)

    def _period_starts(self) -> Iterator[datetime]:
        """Yield period anchor datetimes from dtstart, stepping INTERVAL."""
        k = 0
        while True:
            yield self._period_anchor(k)
            k += 1

    def _period_candidates(self, anchor: datetime) -> list[datetime]:
        """All occurrence datetimes inside one period, sorted."""
        tod = (self.dtstart.hour, self.dtstart.minute,
               self.dtstart.second, self.dtstart.microsecond)

        def at(day: datetime) -> datetime:
            out = day.replace(hour=tod[0], minute=tod[1],
                              second=tod[2], microsecond=tod[3])
            if out.tzinfo is None and self.dtstart.tzinfo is not None:
                out = out.replace(tzinfo=self.dtstart.tzinfo)
            return out

        if self.freq == "MINUTELY":
            return [anchor]
        if self.freq == "HOURLY":
            return [anchor]
        if self.freq == "DAILY":
            return [at(anchor)] if self._day_ok(anchor) else []
        if self.freq == "WEEKLY":
            days = [anchor + timedelta(days=i) for i in range(7)]
            want = ({wd for _, wd in self.byday}
                    if self.byday else {self.dtstart.weekday()})
            return sorted(at(d) for d in days
                          if d.weekday() in want and self._day_ok(d))
        if self.freq == "MONTHLY":
            last = _calendar.monthrange(anchor.year, anchor.month)[1]
            days = [datetime(anchor.year, anchor.month, d)
                    for d in range(1, last + 1)]
            if not (self.byday or self.bymonthday or self.bymonth):
                # Default: same day-of-month as dtstart.  ``clamp``
                # (default, historical): Jan 31 → Feb 28.  ``skip``
                # (RFC 5545): months without that day have no firing.
                if self.month_end == "skip" and self.dtstart.day > last:
                    days = []
                else:
                    day = min(self.dtstart.day, last)
                    days = [datetime(anchor.year, anchor.month, day)]
            cands = sorted(at(d) for d in days if self._day_ok(d))
            return self._apply_bysetpos(cands)
        # YEARLY
        months = self.bymonth or [self.dtstart.month]
        cands: list[datetime] = []
        for month in sorted(set(months)):
            last = _calendar.monthrange(anchor.year, month)[1]
            if not (self.byday or self.bymonthday):
                if self.month_end == "skip" and self.dtstart.day > last:
                    mdays = []
                else:
                    day = min(self.dtstart.day, last)
                    mdays = [datetime(anchor.year, month, day)]
            else:
                mdays = [datetime(anchor.year, month, d)
                         for d in range(1, last + 1)]
            cands.extend(at(d) for d in mdays if self._day_ok(d))
        cands.sort()
        return self._apply_bysetpos(cands)

    def _apply_bysetpos(self, cands: list[datetime]) -> list[datetime]:
        if not self.bysetpos or not cands:
            return cands
        n = len(cands)
        picked = set()
        for pos in self.bysetpos:
            idx = pos - 1 if pos > 0 else n + pos
            if 0 <= idx < n:
                picked.add(cands[idx])
        return sorted(picked)

    # ── bounded, skip-ahead occurrence stream ────────────────────────
    def _horizon(self) -> timedelta:
        years = float(getattr(self, "search_horizon_years", 10.0) or 0.0)
        return timedelta(days=366 * years) if years > 0 else timedelta.max

    def _base_candidates_from(self, k0: int,
                              not_before: datetime | None,
                              ) -> Iterator[datetime]:
        """Rule occurrences (pre exdate/rdate merge) from period ``k0``.

        Bounded: stops when period anchors run more than the search
        horizon past ``not_before`` (or dtstart) with no candidate —
        a never-matching rule (``FREQ=MONTHLY;BYMONTH=2;
        BYMONTHDAY=31``) terminates instead of looping forever — and
        after ``search_max_periods`` periods regardless.
        """
        max_periods = int(getattr(self, "search_max_periods", 0) or 0)
        anchor_limit = None
        horizon = self._horizon()
        if horizon != timedelta.max:
            base = not_before if not_before is not None else self.dtstart
            try:
                anchor_limit = base + horizon
            except OverflowError:
                anchor_limit = None
        k = k0
        scanned = 0
        while True:
            if max_periods and scanned >= max_periods:
                return
            try:
                anchor = self._period_anchor(k)
            except (OverflowError, ValueError):
                return
            if anchor_limit is not None and anchor > anchor_limit:
                return
            if self.until is not None and anchor > self.until \
                    and self.freq in ("MINUTELY", "HOURLY", "DAILY"):
                # Later periods only get later; WEEKLY+ candidates can
                # still sit inside this period, so only sub-weekly
                # anchors prove exhaustion.  (Candidate-level UNTIL
                # filtering below handles the rest; the horizon bound
                # terminates the scan either way.)
                if anchor > self.until + timedelta(days=8):
                    return
            scanned += 1
            k += 1
            for occ in self._period_candidates(anchor):
                if occ < self.dtstart:
                    continue
                if self.until is not None and occ > self.until:
                    continue
                yield occ
                # A yield resets the never-match clock: the horizon
                # bounds the GAP between occurrences, not the series.
                if anchor_limit is not None and horizon != timedelta.max:
                    try:
                        anchor_limit = occ + horizon
                    except OverflowError:
                        anchor_limit = None

    def _is_base_occurrence(self, when: datetime) -> bool:
        if when < self.dtstart:
            return False
        if self.until is not None and when > self.until:
            return False
        k = self._period_index_near(when)
        for kk in range(max(0, k - 1), k + 3):
            try:
                anchor = self._period_anchor(kk)
            except (OverflowError, ValueError):
                continue
            if when in self._period_candidates(anchor):
                return True
        return False

    def _count_merged_before(self, bound: datetime,
                             inclusive: bool) -> int:
        """Merged-stream occurrences ``<= bound`` (``< bound`` if
        ``inclusive`` — i.e. strictly before the first wanted one).

        Needed so COUNT stays truthful after skip-ahead.  Sub-daily
        and unfiltered-daily rules count arithmetically; coarser
        rules walk periods (a decade of months is 120 iterations).
        """
        def wanted(occ: datetime) -> bool:
            return occ < bound if inclusive else occ <= bound

        if bound < self.dtstart:
            return 0
        k_end = self._period_index_near(bound) + 3
        arithmetic = (
            self.freq in ("MINUTELY", "HOURLY")
            or (self.freq == "DAILY" and not (
                self.byday or self.bymonthday or self.bymonth)))
        base_count = 0
        if arithmetic:
            # One candidate per period, on the dtstart grid.
            first = self.dtstart
            unit = {"MINUTELY": timedelta(minutes=self.interval),
                    "HOURLY": timedelta(hours=self.interval),
                    "DAILY": timedelta(days=self.interval)}[self.freq]
            cap = bound
            cap_inclusive = not inclusive
            if self.until is not None and self.until < cap:
                cap, cap_inclusive = self.until, True
            if cap >= first or (not cap_inclusive and cap > first):
                span = (cap - first) / unit
                base_count = int(span) + (1 if cap_inclusive
                                          or span != int(span) else 0)
                base_count = max(0, base_count)
                # DST wall/instant skew can move the true count by a
                # period near the boundary; verify the tail grid
                # points against the real candidate generator.
                for i in range(max(0, base_count - 2), base_count + 2):
                    cands = self._period_candidates(
                        self._period_anchor(i))
                    if not cands:
                        continue
                    occ = cands[0]
                    should = wanted(occ) and (
                        self.until is None or occ <= self.until)
                    if should and i >= base_count:
                        base_count = i + 1
                    elif not should and i == base_count - 1:
                        base_count = i
        else:
            for k in range(k_end):
                try:
                    anchor = self._period_anchor(k)
                except (OverflowError, ValueError):
                    break
                for occ in self._period_candidates(anchor):
                    if occ < self.dtstart:
                        continue
                    if self.until is not None and occ > self.until:
                        continue
                    if wanted(occ):
                        base_count += 1
        exset = set(self.exdates)
        excluded = sum(1 for d in exset
                       if wanted(d) and self._is_base_occurrence(d))
        extras = sum(1 for d in set(self.rdates)
                     if d >= self.dtstart and d not in exset
                     and (self.until is None or d <= self.until)
                     and wanted(d) and not self._is_base_occurrence(d))
        return base_count - excluded + extras

    def _iter_from(self, after: datetime,
                   inclusive: bool) -> Iterator[datetime]:
        """Merged occurrences after ``after`` (``>=`` if inclusive),
        COUNT/UNTIL honoured, skip-ahead from the anchor."""
        exset = set(self.exdates)
        extras = sorted(
            d for d in set(self.rdates)
            if d >= self.dtstart and d not in exset
            and (self.until is None or d <= self.until)
            and (d > after or (inclusive and d == after)))
        seen = self._count_merged_before(after, inclusive) \
            if self.count is not None else 0
        if self.count is not None and seen >= self.count:
            return
        k0 = self._period_index_near(after)
        stream = self._base_candidates_from(k0, after)
        nxt = None
        for occ in stream:
            if (occ > after or (inclusive and occ == after)) and occ not in exset:
                nxt = occ
                break
        idx = 0
        while True:
            extra = extras[idx] if idx < len(extras) else None
            if nxt is None and extra is None:
                return
            if extra is not None and (nxt is None or extra <= nxt):
                occ = extra
                idx += 1
                if nxt == occ:
                    nxt = next(
                        (o for o in stream if o not in exset), None)
            else:
                occ = nxt
                nxt = next((o for o in stream if o not in exset), None)
            yield occ
            seen += 1
            if self.count is not None and seen >= self.count:
                return

    def occurrences(self, limit: int = 100_000) -> Iterator[datetime]:
        """Yield occurrences from dtstart (bounded by COUNT/UNTIL/limit).

        ``exdates`` are skipped even when the rule matches them and
        ``rdates`` are merged into the stream in chronological order
        (dateutil ``rruleset`` semantics).  COUNT / UNTIL / ``limit``
        apply to the merged stream.  A never-matching rule terminates
        via the search horizon instead of looping forever.
        ``limit <= 0`` means no limit.
        """
        # Start just before dtstart so dtstart itself is included.
        start = self.dtstart - timedelta(microseconds=1)
        for n, occ in enumerate(
                self._iter_from(start, inclusive=False), start=1):
            yield occ
            if limit and limit > 0 and n >= limit:
                return

    def _first_after(self, after: datetime, inclusive: bool) -> datetime | None:
        return next(self._iter_from(after, inclusive), None)

    def after(self, after: datetime, *, inclusive: bool = False,
              horizon_years: float | None = None,
              max_periods: int | None = None) -> datetime | None:
        """Next occurrence strictly after ``after`` (``>=`` if inclusive).

        Skip-ahead: an anchor years in the past costs O(1) periods,
        not one iteration per missed occurrence.  Returns None when
        the series is exhausted (COUNT/UNTIL) or no occurrence exists
        within the search horizon (``horizon_years`` / the rule's
        ``search_horizon_years``, default 10 years; ``max_periods``
        caps periods scanned) — a never-matching rule terminates
        with None instead of hanging.  Naive/tz-aware datetimes
        compare against dtstart as given; mixing naive and aware
        raises TypeError from the comparison — keep both on the
        same footing.
        """
        if horizon_years is None and max_periods is None:
            return self._first_after(after, inclusive)
        import dataclasses as _dc
        clone = _dc.replace(
            self,
            search_horizon_years=(self.search_horizon_years
                                  if horizon_years is None
                                  else horizon_years),
            search_max_periods=(self.search_max_periods
                                if max_periods is None else max_periods))
        return clone._first_after(after, inclusive)

    def between(self, after: datetime, before: datetime,
                *, inclusive: bool = False) -> list[datetime]:
        """Occurrences in the open interval ``(after, before)``.

        With ``inclusive=True`` the endpoints are included.  Skip-ahead
        from the anchor; the scan stops at ``before``.
        """
        out: list[datetime] = []
        for occ in self._iter_from(after, inclusive):
            if occ > before or (occ == before and not inclusive):
                break
            out.append(occ)
        return out

    def next_n(self, n: int, after: datetime | None = None) -> list[datetime]:
        """Next ``n`` occurrences strictly after ``after`` (default: now)."""
        if n <= 0:
            return []
        base = (after if after is not None
                else datetime.now(tz=self.dtstart.tzinfo))
        out: list[datetime] = []
        for occ in self._iter_from(base, inclusive=False):
            out.append(occ)
            if len(out) >= n:
                break
        return out

    # ── convenience ──
    def next_timestamp(self, after_ts: float, tz: str = "") -> float | None:
        """Next occurrence after a unix timestamp, in an IANA zone.

        An unknown zone raises :class:`CronTimezoneError` by name —
        never a silent fall-back to another zone.
        """
        zone = _resolve_cron_tz(tz)
        if zone is None:
            zone = self.dtstart.tzinfo
        after = datetime.fromtimestamp(after_ts, tz=zone)
        if (after.tzinfo is None) != (self.dtstart.tzinfo is None):
            after = _align_footing(after, self.dtstart)
        nxt = self.after(after)
        return nxt.timestamp() if nxt is not None else None

def parse_rrule(text: str, dtstart: datetime | None = None,
                **kwargs: Any) -> RRule:
    """Parse and validate an RRULE string → :class:`RRule`.

    ``month_end`` / ``search_horizon_years`` / ``search_max_periods``
    pass through to :meth:`RRule.parse`.
    """
    return RRule.parse(text, dtstart, **kwargs)


def _align_footing(dt: datetime, ref: datetime) -> datetime:
    """Put ``dt`` on ``ref``'s naive/aware footing (never raises)."""
    if (dt.tzinfo is None) == (ref.tzinfo is None):
        return dt
    if ref.tzinfo is None:
        return dt.replace(tzinfo=None)
    return dt.replace(tzinfo=ref.tzinfo)


def parse_rrule_set(text: str, dtstart: datetime | None = None) -> RRule:
    """Parse a multi-line iCalendar-ish recurrence set.

    Understands ``DTSTART:``, ``RRULE:`` (or a bare ``FREQ=…`` line),
    ``EXDATE:`` and ``RDATE:`` lines with comma-separated values, e.g.::

        DTSTART:20260105T090000
        RRULE:FREQ=WEEKLY;BYDAY=MO,WE,FR
        EXDATE:20260112T090000

    Returns an :class:`RRule` with ``exdates``/``rdates`` populated.
    Raises ValueError on garbage.
    """
    dt = dtstart
    rule_text: str | None = None
    exdates: list[datetime] = []
    rdates: list[datetime] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("DTSTART:"):
            dt = _parse_until(line[8:])
        elif upper.startswith("RRULE:"):
            rule_text = line[6:]
        elif upper.startswith("EXDATE:"):
            exdates.extend(_parse_until(v)
                           for v in line[7:].split(",") if v.strip())
        elif upper.startswith("RDATE:"):
            rdates.extend(_parse_until(v)
                          for v in line[6:].split(",") if v.strip())
        elif "=" in line and rule_text is None:
            rule_text = line  # bare "FREQ=…;…" value on its own line
        else:
            raise ValueError(f"bad recurrence-set line: {raw_line!r}")
    if rule_text is None:
        raise ValueError("recurrence set needs an RRULE")
    rule = RRule.parse(rule_text, dt)
    ref = rule.dtstart
    rule.exdates = tuple(_align_footing(d, ref) for d in exdates)
    rule.rdates = tuple(_align_footing(d, ref) for d in rdates)
    return rule


def prev_cron(expr: str, before: datetime, timezone: str = "") -> float:
    """Most recent firing strictly before ``before`` matching the cron.

    Mirror of :func:`next_cron` (same exhaustive horizon, same DST
    semantics, same named errors).  ``timezone`` is an IANA name —
    the search runs on that zone's wall clock.  Returns a unix
    timestamp.
    """
    spec = CronSpec(expr)  # parsed once; raises on garbage
    tz = _resolve_cron_tz(timezone)
    found = _cron_search(spec, before, tz, forward=False)
    if found is None:
        raise CronNeverMatchesError(
            f"cron expression can never match (no matching day in a "
            f"full leap cycle): {expr!r}")
    return found


# ── human-readable schedule descriptions ───────────────────────────────────
# crontab.guru / cron-descriptor style: never show a raw cron string to a
# user when a sentence will do.  Implemented natively (stdlib only).

_MONTH_NAMES = ["", "January", "February", "March", "April", "May", "June",
                "July", "August", "September", "October", "November",
                "December"]
_WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                  "Saturday", "Sunday"]                      # Monday=0
_CRON_DOW_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday",
                   "Friday", "Saturday"]                     # cron: 0=Sunday


def _t12(hour: int, minute: int) -> str:
    """'9:00 AM' style 12-hour clock."""
    suffix = "AM" if hour < 12 else "PM"
    return f"{hour % 12 or 12}:{minute:02d} {suffix}"


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _join_names(names: list[str]) -> str:
    names = list(names)
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _detect_step(vals: set[int], lo: int, hi: int) -> int | None:
    """Step ``n`` when ``vals`` is exactly ``range(lo, hi+1, n)``, else None."""
    s = sorted(vals)
    if len(s) < 2:
        return None
    step = s[1] - s[0]
    if step < 2:
        return None
    return step if s == list(range(lo, hi + 1, step)) else None


def _is_contiguous(vals: list[int]) -> bool:
    s = sorted(vals)
    return len(s) > 1 and s == list(range(s[0], s[-1] + 1))


def _describe_dom(dom: _DomMatcher) -> str:
    bits: list[str] = []
    if dom.days:
        days = sorted(dom.days)
        label = _join_names([_ordinal(d) for d in days])
        bits.append(f"on day {label} of the month" if len(days) == 1
                    else f"on days {label} of the month")
    if dom.last_day:
        bits.append("on the last day of the month")
    if dom.last_weekday:
        bits.append("on the last weekday of the month")
    if dom.nearest:
        days = sorted(dom.nearest)
        label = _join_names([f"day {d}" for d in days])
        bits.append(f"on the weekday nearest {label}")
    return " or ".join(bits)


def _describe_dow(dow: _DowMatcher) -> str:
    bits: list[str] = []
    if dow.days:
        days = sorted(dow.days)
        names = [_CRON_DOW_NAMES[d] for d in days]
        if _is_contiguous(days):
            bits.append(f"on {names[0]} through {names[-1]}")
        else:
            bits.append(f"on {_join_names(names)}")
    for cron_dow in sorted(dow.nth):
        for k in sorted(dow.nth[cron_dow]):
            bits.append(f"on the {_ordinal(k)} "
                        f"{_CRON_DOW_NAMES[cron_dow]} of the month")
    for cron_dow in sorted(dow.last):
        bits.append(f"on the last {_CRON_DOW_NAMES[cron_dow]} of the month")
    return " or ".join(bits)


def _describe_months(months: list[int]) -> str:
    names = [_MONTH_NAMES[m] for m in months]
    if _is_contiguous(months):
        return f"in {names[0]} through {names[-1]}"
    return f"only in {_join_names(names)}"


def describe_cron(expr: str) -> str:
    """Human-readable description of a 5-field cron expression.

    ``"30 11 * * 1-5"`` → ``"At 11:30 AM, on Monday through Friday"``.
    Extended fields are described too (``L`` → "last day of the month",
    ``5#3`` → "3rd Friday of the month").  Raises ValueError on garbage.
    """
    spec = parse_cron(expr)
    minutes = sorted(spec.minute)
    hours = sorted(spec.hour)

    if minutes == list(range(60)) and hours == list(range(24)):
        time_s = "Every minute"
    elif minutes == [0] and hours == list(range(24)):
        time_s = "Every hour"
    else:
        mstep = _detect_step(spec.minute, 0, 59)
        hstep = _detect_step(spec.hour, 0, 23)
        if mstep and hours == list(range(24)):
            time_s = f"Every {mstep} minutes"
        elif hstep and minutes == [0]:
            time_s = f"Every {hstep} hours"
        elif mstep and len(hours) == 1:
            time_s = (f"Every {mstep} minutes between "
                      f"{_t12(hours[0], 0)} and {_t12(hours[0], 59)}")
        elif len(minutes) == 1 and len(hours) == 1:
            time_s = f"At {_t12(hours[0], minutes[0])}"
        elif len(minutes) * len(hours) <= 6:
            times = ", ".join(_t12(h, m) for h in hours for m in minutes)
            time_s = f"At {times}"
        else:
            time_s = (f"At minutes {', '.join(map(str, minutes))} "
                      f"past hours {', '.join(map(str, hours))}")

    day_s = ""
    if spec.dom.restricted and spec.dow.restricted:
        # classic cron OR semantics between the two day fields
        day_s = f", {_describe_dom(spec.dom)} or {_describe_dow(spec.dow)}"
    elif spec.dom.restricted:
        day_s = f", {_describe_dom(spec.dom)}"
    elif spec.dow.restricted:
        day_s = f", {_describe_dow(spec.dow)}"

    month_s = ""
    if spec.month != set(range(1, 13)):
        month_s = f", {_describe_months(sorted(spec.month))}"

    return time_s + day_s + month_s


def _describe_rrule_monthday(rule: RRule) -> str:
    if rule.bymonthday:
        pos = sorted(d for d in rule.bymonthday if d > 0)
        neg = sorted(d for d in rule.bymonthday if d < 0)
        bits = []
        if pos:
            label = _join_names([_ordinal(d) for d in pos])
            bits.append(f"on day {label}" if len(pos) == 1
                        else f"on days {label}")
        if neg:
            bits.append("on the last day of the month" if neg == [-1]
                        else f"on {_join_names([_ordinal(-d) for d in neg])} "
                             "days before month end")
        return " " + " and ".join(bits)
    if rule.byday:
        ords = [(o, wd) for o, wd in rule.byday if o is not None]
        plains = sorted({wd for o, wd in rule.byday if o is None})
        if ords and not plains:
            bits = []
            for ordinal, wd in ords:
                name = _WEEKDAY_NAMES[wd]
                bits.append(f"on the last {name}" if ordinal == -1
                            else f"on the {_ordinal(ordinal)} {name}")
            return " " + _join_names(bits)
        if plains and rule.bysetpos:
            names = [_WEEKDAY_NAMES[w] for w in plains]
            pos = "last" if -1 in rule.bysetpos else _ordinal(rule.bysetpos[0])
            return f" on the {pos} {_join_names(names)}"
        if plains:
            return f" on {_join_names([_WEEKDAY_NAMES[w] for w in plains])}"
    return f" on day {rule.dtstart.day}"


def describe_rrule(rule_text: str) -> str:
    """Human-readable description of an RRULE.

    ``"FREQ=MONTHLY;BYDAY=2TU"`` → ``"Every month on the 2nd Tuesday"``.
    Raises ValueError on garbage.
    """
    rule = parse_rrule(rule_text)
    n = rule.interval

    def every(unit: str) -> str:
        return f"Every {unit}" if n == 1 else f"Every {n} {unit}s"

    tod = _t12(rule.dtstart.hour, rule.dtstart.minute)
    if rule.freq == "MINUTELY":
        s = every("minute")
    elif rule.freq == "HOURLY":
        s = every("hour")
    elif rule.freq == "DAILY":
        s = every("day") + f" at {tod}"
    elif rule.freq == "WEEKLY":
        s = every("week")
        if rule.byday:
            days = sorted({wd for _, wd in rule.byday},
                          key=lambda w: (w - rule.wkst) % 7)
        else:
            days = [rule.dtstart.weekday()]
        s += f" on {_join_names([_WEEKDAY_NAMES[w] for w in days])} at {tod}"
    elif rule.freq == "MONTHLY":
        s = every("month") + _describe_rrule_monthday(rule) + f" at {tod}"
    else:  # YEARLY
        s = every("year")
        if rule.bymonth:
            s += (" in " + _join_names(
                [_MONTH_NAMES[m] for m in sorted(set(rule.bymonth))]))
        s += _describe_rrule_monthday(rule) + f" at {tod}"
    if rule.count:
        s += f", {rule.count} time{'s' if rule.count != 1 else ''}"
    if rule.until:
        s += f", until {rule.until.strftime('%B %d, %Y')}"
    return s


# ── natural-language schedule / datetime parsing ────────────────────────────
# stdlib-only take on the parsedatetime/dateparser pattern set: the phrases
# users actually type ("in 20 minutes", "every weekday at 9am").  Deliberately
# a curated pattern set rather than full NLP — every accepted phrase is
# tested, every miss raises a helpful ValueError.

_WEEKDAY_WORDS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}
_MONTH_WORDS = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12,
    "dec": 12,
}
_ORDINAL_WORDS = {
    "1st": 1, "first": 1, "2nd": 2, "second": 2, "3rd": 3, "third": 3,
    "4th": 4, "fourth": 4, "5th": 5, "fifth": 5, "last": -1,
}
_TIME_RE = re.compile(
    r"^\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\s*$", re.IGNORECASE)


def _parse_time_token(token: str) -> tuple[int, int]:
    """'9am' / '9:30pm' / '21:15' / '9' → (hour, minute).  Raises ValueError."""
    m = _TIME_RE.match(token or "")
    if not m:
        raise ValueError(f"not a time: {token!r}")
    hour, minute_s, meridiem = int(m.group(1)), m.group(2), m.group(3)
    minute = int(minute_s) if minute_s else 0
    if not (0 <= minute <= 59):
        raise ValueError(f"bad minutes in {token!r}")
    if meridiem:
        if not 1 <= hour <= 12:
            raise ValueError(f"bad hour in {token!r}")
        pm = meridiem[0].lower() == "p"
        hour = (hour % 12) + (12 if pm else 0)
    elif not 0 <= hour <= 23:
        raise ValueError(f"bad hour in {token!r}")
    return hour, minute


def _split_at_time(text: str) -> tuple[str, str | None]:
    """Split 'tomorrow at 8am' → ('tomorrow', '8am'); 'at 9' → ('', '9')."""
    m = re.match(r"^(?:(.*?)\s+)?at\s+(.+)$", text.strip(), re.IGNORECASE)
    if m:
        return (m.group(1) or "").strip(), m.group(2).strip()
    return text.strip(), None


def parse_natural_datetime(text: str, *,
                           now: datetime | None = None,
                           tz: str | None = None) -> datetime:
    """Parse a natural-language datetime → :class:`datetime`.

    Understands (case-insensitive): ``now``; ``in 20 minutes`` / ``in an
    hour`` / ``in 3 days`` / ``in 2 weeks``; ``tomorrow`` / ``today`` /
    ``tonight`` (each optionally ``at 8am``); ``next monday`` / ``this fri``
    / bare ``wednesday`` (optionally ``at …``); ``noon`` / ``midnight``;
    ``at 9:30pm`` / bare ``9:30pm`` (today if future else tomorrow);
    ``oct 15`` / ``15 oct`` / ``2026-10-15`` / ``2026-10-15 14:30``.

    ``now`` anchors relative phrases (default: current time).  ``tz`` is an
    optional IANA name — the result is aware in that zone; without it the
    result is naive local time.  Raises ValueError when nothing matches.
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("empty datetime text")
    zone = None
    if (tz or "").strip():
        try:
            zone = ZoneInfo(tz.strip())
        except ZoneInfoNotFoundError:
            raise CronTimezoneError(f"unknown timezone: {tz!r}")
    base = now or datetime.now(tz=zone)

    def aware(dt: datetime) -> datetime:
        if zone is not None and dt.tzinfo is None:
            return dt.replace(tzinfo=zone)
        return dt

    lowered = raw.lower()

    if lowered == "now":
        return base

    # ISO first ("2026-10-15", "2026-10-15 14:30")
    try:
        return aware(datetime.fromisoformat(raw))
    except ValueError:
        _log.debug("recurrence.parse_natural_datetime failed", exc_info=True)

    # "in N <unit>" / "in a minute"
    m = re.fullmatch(
        r"in\s+(a|an|\d+)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?|"
        r"days?|weeks?)\b\s*(.*)", lowered)
    if m:
        qty_s, unit, rest = m.group(1), m.group(2), m.group(3).strip()
        qty = 1 if qty_s in ("a", "an") else int(qty_s)
        if rest:
            raise ValueError(
                f"don't know how to handle {raw!r} — try 'in {qty_s} {unit}'")
        kwargs: dict[str, float] = {}
        if unit.startswith("sec"):
            kwargs["seconds"] = qty
        elif unit.startswith("min"):
            kwargs["minutes"] = qty
        elif unit.startswith("hour") or unit.startswith("hr"):
            kwargs["hours"] = qty
        elif unit.startswith("day"):
            kwargs["days"] = qty
        else:
            kwargs["weeks"] = qty
        return aware(base + timedelta(**kwargs))

    date_part, time_part = _split_at_time(raw)
    d = date_part.lower()

    def at_time(default_h: int, default_m: int = 0) -> tuple[int, int]:
        if time_part:
            return _parse_time_token(time_part)
        return default_h, default_m

    # relative day words
    if d in ("today",):
        h, mi = at_time(base.hour, base.minute)
        if time_part:
            dt = base.replace(hour=h, minute=mi, second=0, microsecond=0)
            return aware(dt)
        return base
    if d == "tonight":
        h, mi = at_time(20)
        return aware(base.replace(hour=h, minute=mi, second=0, microsecond=0))
    if d == "tomorrow":
        h, mi = at_time(9)
        day = (base + timedelta(days=1)).replace(
            hour=h, minute=mi, second=0, microsecond=0)
        return aware(day)
    if d in ("noon", "midday"):
        dt = base.replace(hour=12, minute=0, second=0, microsecond=0)
        if dt <= base:
            dt += timedelta(days=1)
        return aware(dt)
    if d == "midnight":
        dt = (base + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0)
        return aware(dt)

    # weekday words: "next monday", "this fri", "wednesday"
    m = re.fullmatch(r"(next|this)?\s*([a-z]+)", d)
    if m and m.group(2) in _WEEKDAY_WORDS:
        which, target = m.group(1), _WEEKDAY_WORDS[m.group(2)]
        h, mi = at_time(9)
        if which == "next":
            delta = (target - base.weekday()) % 7 + 7
        elif which == "this":
            delta = (target - base.weekday()) % 7
        else:
            delta = (target - base.weekday()) % 7
            if delta == 0 and time_part:
                probe = base.replace(hour=h, minute=mi,
                                     second=0, microsecond=0)
                if probe <= base:
                    delta = 7
        dt = (base + timedelta(days=delta)).replace(
            hour=h, minute=mi, second=0, microsecond=0)
        return aware(dt)

    # month-day words: "oct 15", "15 october", "oct 15 2027"
    m = re.fullmatch(
        r"([a-z]+)\s+(\d{1,2})(?:\s*,?\s*(\d{4}))?", d)
    m2 = re.fullmatch(
        r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+)(?:\s*,?\s*(\d{4}))?", d)
    mm = m or m2
    if mm:
        if m:
            mon_w, day_s, year_s = mm.group(1), mm.group(2), mm.group(3)
        else:
            day_s, mon_w, year_s = mm.group(1), mm.group(2), mm.group(3)
        if mon_w in _MONTH_WORDS:
            month, day = _MONTH_WORDS[mon_w], int(day_s)
            year = int(year_s) if year_s else base.year
            h, mi = at_time(9)
            try:
                dt = base.replace(year=year, month=month, day=day,
                                  hour=h, minute=mi, second=0, microsecond=0)
            except ValueError:
                raise ValueError(f"not a real date: {raw!r}")
            if year_s is None and dt <= base:
                try:
                    dt = dt.replace(year=year + 1)
                except ValueError:
                    raise ValueError(f"not a real date: {raw!r}")
            return aware(dt)

    # bare time: "9:30pm" / "at 9" → today if future else tomorrow
    time_token: str | None = None
    if time_part:
        time_token = time_part
    elif not d or d == "at":
        time_token = ""
    else:
        try:
            _parse_time_token(d)
            time_token = d
        except ValueError:
            time_token = None
    if time_token is not None:
        try:
            h, mi = _parse_time_token(time_token)
        except ValueError:
            raise ValueError(
                f"don't understand {raw!r} — try 'in 20 minutes', "
                "'tomorrow at 8am', 'next monday at 9', 'oct 15'")
        dt = base.replace(hour=h, minute=mi, second=0, microsecond=0)
        if dt <= base:
            dt += timedelta(days=1)
        return aware(dt)

    raise ValueError(
        f"don't understand {raw!r} — try 'in 20 minutes', 'tomorrow at 8am', "
        "'next monday at 9', 'oct 15'")


def parse_natural_schedule(text: str) -> tuple[str, str]:
    """Parse a natural-language schedule → ``(kind, expression)``.

    ``kind`` is ``"cron"`` (5-field expression) or ``"rrule"`` (RFC 5545).
    Understands: ``every minute``; ``every 5 minutes``; ``hourly`` / ``every
    2 hours``; ``daily at 9am`` / ``every day at 18:30``; ``every weekday at
    9am``; ``weekends at 10am``; ``weekly on monday at 8am`` / ``every friday
    at 5pm``; ``monthly on the 15th`` / ``monthly``; ``every 3 days at 9am``;
    ``every 2nd tuesday``; ``last friday of the month``; ``yearly on jan 1``.

    A missing time defaults to 9:00 AM.  Raises ValueError when the text
    doesn't match a known pattern.
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("empty schedule text")
    lowered = re.sub(r"\s+", " ", raw.lower())

    # optional trailing "at <time>" (default 9:00)
    time_part: str | None = None
    m = re.match(r"^(.*?)\s+at\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm)?)$",
                 lowered)
    if m:
        lowered, time_part = m.group(1).strip(), m.group(2).strip()
    hour, minute = _parse_time_token(time_part) if time_part else (9, 0)

    if lowered in ("every minute", "each minute"):
        return "cron", "* * * * *"

    m = re.fullmatch(r"every (\d+) minutes?", lowered)
    if m:
        return "cron", f"*/{int(m.group(1))} * * * *"

    if lowered in ("hourly", "every hour"):
        return "cron", "0 * * * *"
    m = re.fullmatch(r"every (\d+) hours?", lowered)
    if m:
        return "cron", f"{minute} */{int(m.group(1))} * * *"

    if lowered in ("daily", "every day", "each day"):
        return "cron", f"{minute} {hour} * * *"

    if lowered in ("weekdays", "every weekday", "weekdays only",
                   "monday to friday", "mon-fri"):
        return "cron", f"{minute} {hour} * * MON-FRI"
    if lowered in ("weekends", "every weekend", "weekend"):
        return "cron", f"{minute} {hour} * * SAT,SUN"

    m = re.fullmatch(r"(?:weekly|every week)(?: on ([a-z]+))?", lowered)
    if m:
        wd = m.group(1)
        if wd:
            if wd not in _WEEKDAY_WORDS:
                raise ValueError(f"unknown weekday: {wd!r}")
            cron_dow = (_WEEKDAY_WORDS[wd] + 1) % 7  # cron: Sunday=0
            return "cron", f"{minute} {hour} * * {cron_dow}"
        return "cron", f"{minute} {hour} * * 1"  # bare "weekly" → Monday
    m = re.fullmatch(r"every ([a-z]+)", lowered)
    if m and m.group(1) in _WEEKDAY_WORDS:
        cron_dow = (_WEEKDAY_WORDS[m.group(1)] + 1) % 7
        return "cron", f"{minute} {hour} * * {cron_dow}"

    m = re.fullmatch(r"monthly(?: on the (\d{1,2})(?:st|nd|rd|th)?)?", lowered)
    if m:
        day = int(m.group(1)) if m.group(1) else 1
        if not 1 <= day <= 31:
            raise ValueError(f"bad day of month: {m.group(1)!r}")
        return "cron", f"{minute} {hour} {day} * *"

    m = re.fullmatch(r"every (\d+) days?", lowered)
    if m:
        return "rrule", f"FREQ=DAILY;INTERVAL={int(m.group(1))}"

    m = re.fullmatch(r"every (1st|2nd|3rd|4th|5th|first|second|third|fourth|"
                     r"fifth|last) ([a-z]+)", lowered)
    if m and m.group(2) in _WEEKDAY_WORDS:
        ordinal, wd = _ORDINAL_WORDS[m.group(1)], m.group(2).upper()[:2]
        if ordinal == -1:
            return "rrule", f"FREQ=MONTHLY;BYDAY={wd};BYSETPOS=-1"
        return "rrule", f"FREQ=MONTHLY;BYDAY={ordinal}{wd}"

    m = re.fullmatch(r"(1st|2nd|3rd|4th|5th|first|second|third|fourth|fifth|"
                     r"last) ([a-z]+) of the month", lowered)
    if m and m.group(2) in _WEEKDAY_WORDS:
        ordinal, wd = _ORDINAL_WORDS[m.group(1)], m.group(2).upper()[:2]
        if ordinal == -1:
            return "rrule", f"FREQ=MONTHLY;BYDAY={wd};BYSETPOS=-1"
        return "rrule", f"FREQ=MONTHLY;BYDAY={ordinal}{wd}"

    m = re.fullmatch(r"yearly(?: on ([a-z]+) (\d{1,2})(?:st|nd|rd|th)?)?",
                     lowered)
    if m:
        if m.group(1):
            if m.group(1) not in _MONTH_WORDS:
                raise ValueError(f"unknown month: {m.group(1)!r}")
            month, day = _MONTH_WORDS[m.group(1)], int(m.group(2))
            return "cron", f"{minute} {hour} {day} {month} *"
        return "cron", f"{minute} {hour} 1 1 *"

    raise ValueError(
        f"don't understand schedule {raw!r} — try 'every weekday at 9am', "
        "'daily at 6pm', 'every 2nd tuesday', 'monthly on the 15th'")


