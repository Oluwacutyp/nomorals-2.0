"""Birthday domain model: consent-first contacts, occurrences, banners, wishes.

Wave 25. WhatsApp's reported birthday reminders (WABetaInfo beta teardown,
reportedly rolling out Dec 2026) gate the group banner to groups of at most
32 members. Devon surpasses that: the banner works for *every* group size,
but privacy is stricter than a size cap -- a person appears only if they
opted in *for that tenant*, age is shown only with separate age consent,
and every record carries provenance for where the date came from.

Nothing here performs I/O. Persistence lives in :mod:`.store`, behaviour in
:mod:`.service`, delivery behind the transport protocol in :mod:`.transport`.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, time
from enum import StrEnum


class ConsentState(StrEnum):
    """A person's consent to birthday features within one tenant.

    Consent is per-tenant: opting in inside one group/community/owner
    workspace never leaks into another. The default for any imported or
    third-party-supplied date is ``PENDING`` -- known, but invisible.
    """

    UNKNOWN = "unknown"        # date known, consent never asked
    PENDING = "pending"        # asked / awaiting the person's answer
    OPTED_IN = "opted_in"      # person agreed; features may use the date
    OPTED_OUT = "opted_out"    # person declined; stay silent
    REVOKED = "revoked"        # was opted in, withdrew; stay silent


class BirthdaySource(StrEnum):
    """Provenance: where a birthday date came from."""

    SELF_DECLARED = "self_declared"          # the person told us themselves
    MANUAL_ENTRY = "manual_entry"            # tenant owner typed it in
    CONTACT_IMPORT = "contact_import"        # address-book / contacts sync
    VCARD_IMPORT = "vcard_import"            # vCard-ish dict import
    GROUP_ADMIN = "group_admin"              # a group admin supplied it
    PLATFORM_PROFILE = "platform_profile"    # read from a platform profile


class LeapDayPolicy(StrEnum):
    """When a Feb 29 birthday is observed in a non-leap year."""

    FEB_28 = "feb28"
    MAR_1 = "mar1"
    LEAP_YEARS_ONLY = "leap_years_only"  # no occurrence in non-leap years


class WishStatus(StrEnum):
    PENDING = "pending"
    DISPATCHING = "dispatching"  # claimed; outcome unknown until reconciled
    SENT = "sent"
    CANCELLED = "cancelled"
    FAILED = "failed"


def _require_id(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _require_bool(value: object, name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be a boolean")
    return value


@dataclass(frozen=True)
class BirthdayDate:
    """A month/day with an optional birth year (year is itself private)."""

    month: int
    day: int
    year: int | None = None

    def __post_init__(self) -> None:
        for _name, _value in (("month", self.month), ("day", self.day),
                              ("year", self.year)):
            if _value is not None and (isinstance(_value, bool)
                                       or not isinstance(_value, int)):
                raise ValueError(f"{_name} must be an integer")
        if not 1 <= self.month <= 12:
            raise ValueError(f"month out of range: {self.month}")
        # 2024 is a leap year, so Feb 29 validates; Apr 31 does not.
        max_day = calendar.monthrange(2024, self.month)[1]
        if not 1 <= self.day <= max_day:
            raise ValueError(f"day out of range for month {self.month}: {self.day}")
        if self.year is not None:
            if not 1900 <= self.year <= 2100:
                raise ValueError(f"birth year out of range: {self.year}")
            # A real birth date must exist in its own year (no Feb 29 2023).
            if self.day > calendar.monthrange(self.year, self.month)[1]:
                raise ValueError(
                    f"{self.year}-{self.month:02d}-{self.day:02d} is not a real date"
                )

    @property
    def is_leap_day(self) -> bool:
        return (self.month, self.day) == (2, 29)

    def occurrence_in(self, year: int, policy: LeapDayPolicy) -> date | None:
        """The date this birthday is observed in ``year`` (or None)."""
        if self.is_leap_day and not calendar.isleap(year):
            if policy is LeapDayPolicy.FEB_28:
                return date(year, 2, 28)
            if policy is LeapDayPolicy.MAR_1:
                return date(year, 3, 1)
            return None
        return date(year, self.month, self.day)

    def next_occurrence(
        self, on_or_after: date, policy: LeapDayPolicy
    ) -> date | None:
        """First observed occurrence on/after ``on_or_after``.

        Searches a few years ahead so LEAP_YEARS_ONLY still resolves
        (worst case across a non-leap century year is 8 years).
        """
        for year in range(on_or_after.year, on_or_after.year + 9):
            occ = self.occurrence_in(year, policy)
            if occ is not None and occ >= on_or_after:
                return occ
        return None

    def turning_age(self, occurrence: date) -> int | None:
        if self.year is None:
            return None
        return occurrence.year - self.year

    def iso(self) -> str:
        if self.year is not None:
            return f"{self.year:04d}-{self.month:02d}-{self.day:02d}"
        return f"--{self.month:02d}-{self.day:02d}"

    @classmethod
    def parse(cls, text: str) -> BirthdayDate:
        """Parse ``YYYY-MM-DD``, ``--MM-DD`` or ``MM-DD`` (vCard BDAY forms)."""
        if not isinstance(text, str):
            raise ValueError("birthday date must be a string")
        raw = text.strip()
        parts = [p for p in raw.split("-") if p != ""]
        try:
            if raw.startswith("--") and len(parts) == 2:
                return cls(month=int(parts[0]), day=int(parts[1]))
            if len(parts) == 3:
                return cls(year=int(parts[0]), month=int(parts[1]), day=int(parts[2]))
            if len(parts) == 2:
                return cls(month=int(parts[0]), day=int(parts[1]))
        except ValueError:
            raise
        raise ValueError("unparseable birthday date")


@dataclass
class BirthdayContact:
    """One person's birthday inside one tenant, with consent + provenance."""

    tenant_id: str
    contact_id: str
    display_name: str
    birthday: BirthdayDate
    consent: ConsentState = ConsentState.PENDING
    # Granular consents; all default off and only matter when OPTED_IN.
    share_in_groups: bool = False   # may appear in group banners
    show_age: bool = False          # may show turning age (needs birth year)
    receive_wishes: bool = False    # may receive scheduled wishes
    timezone: str = "UTC"           # person's own tz (day-of anchoring)
    leap_day_policy: LeapDayPolicy = LeapDayPolicy.FEB_28
    source: BirthdaySource = BirthdaySource.MANUAL_ENTRY
    source_detail: str = ""         # e.g. "imported from phone contacts"
    recorded_by: str = ""           # actor who supplied/recorded the date
    evidence_ref: str = ""          # message id / import batch / screenshot ref
    recorded_at: datetime | None = None
    consent_updated_at: datetime | None = None
    consent_updated_by: str = ""

    def __post_init__(self) -> None:
        self.tenant_id = _require_id(self.tenant_id, "tenant_id")
        self.contact_id = _require_id(self.contact_id, "contact_id")
        if not isinstance(self.display_name, str):
            raise ValueError("display_name must be a string")
        self.display_name = self.display_name.strip() or self.contact_id
        if not isinstance(self.birthday, BirthdayDate):
            raise ValueError("birthday must be a BirthdayDate")
        for _name in ("share_in_groups", "show_age", "receive_wishes"):
            _require_bool(getattr(self, _name), _name)
        for _name in ("timezone", "source_detail", "recorded_by",
                      "evidence_ref", "consent_updated_by"):
            if not isinstance(getattr(self, _name), str):
                raise ValueError(f"{_name} must be a string")
        if not self.timezone.strip():
            raise ValueError("timezone must be non-blank")
        for _name in ("recorded_at", "consent_updated_at"):
            _value = getattr(self, _name)
            if _value is not None and (not isinstance(_value, datetime)
                                       or _value.tzinfo is None):
                raise ValueError(f"{_name} must be timezone-aware")
        try:
            if not isinstance(self.consent, ConsentState):
                self.consent = ConsentState(self.consent)
            if not isinstance(self.source, BirthdaySource):
                self.source = BirthdaySource(self.source)
            if not isinstance(self.leap_day_policy, LeapDayPolicy):
                self.leap_day_policy = LeapDayPolicy(self.leap_day_policy)
        except (TypeError, ValueError):
            raise ValueError("invalid birthday enum value") from None

    @property
    def opted_in(self) -> bool:
        return self.consent is ConsentState.OPTED_IN

    @property
    def visible_in_groups(self) -> bool:
        return self.opted_in and self.share_in_groups

    def public_age(self, occurrence: date) -> int | None:
        """Turning age, but only when the person consented to showing it."""
        if not (self.opted_in and self.show_age):
            return None
        return self.birthday.turning_age(occurrence)


@dataclass
class ReminderPreference:
    """How one subscriber in one tenant wants birthday reminders."""

    tenant_id: str
    subscriber_id: str
    timezone: str = "UTC"
    advance_days: tuple[int, ...] = (7, 1, 0)  # includes 0 = day-of
    at_time: time = time(9, 0)                 # local wall-clock send time
    enabled: bool = True

    def __post_init__(self) -> None:
        self.tenant_id = _require_id(self.tenant_id, "tenant_id")
        self.subscriber_id = _require_id(self.subscriber_id, "subscriber_id")
        if isinstance(self.advance_days, (str, bytes)) or not isinstance(
                self.advance_days, (tuple, list, set, frozenset)):
            raise ValueError("advance_days must be a list of integers")
        if any(isinstance(d, bool) or not isinstance(d, int)
               for d in self.advance_days):
            raise ValueError("advance_days must be integers")
        if not isinstance(self.timezone, str) or not self.timezone.strip():
            raise ValueError("timezone must be non-blank")
        if not isinstance(self.at_time, time) or self.at_time.tzinfo is not None:
            raise ValueError("at_time must be a naive wall-clock time")
        _require_bool(self.enabled, "enabled")
        days = sorted(set(self.advance_days), reverse=True)
        if any(d < 0 or d > 366 for d in days):
            raise ValueError("advance_days must be within 0..366")
        self.advance_days = tuple(days)


@dataclass(frozen=True)
class Reminder:
    tenant_id: str
    subscriber_id: str
    contact_id: str
    display_name: str
    occurrence: date
    advance_days: int          # 0 = day-of
    turning_age: int | None    # only if the person consented to show age
    timezone: str

    @property
    def dedupe_key(self) -> str:
        return (
            f"{self.tenant_id}|{self.subscriber_id}|{self.contact_id}"
            f"|{self.occurrence.isoformat()}|{self.advance_days}"
        )

    def text(self) -> str:
        age = f" (turning {self.turning_age})" if self.turning_age else ""
        if self.advance_days == 0:
            return f"Today is {self.display_name}'s birthday{age}!"
        noun = "day" if self.advance_days == 1 else "days"
        return (
            f"{self.display_name}'s birthday{age} is in "
            f"{self.advance_days} {noun} ({self.occurrence.isoformat()})."
        )


@dataclass(frozen=True)
class BannerEntry:
    contact_id: str
    display_name: str
    occurrence: date
    turning_age: int | None    # None unless age consent + known birth year
    is_today: bool
    days_until: int
    milestone: bool = False    # 1/13/16/18/21/30/40/... when age is public

    def text(self) -> str:
        age = f" turns {self.turning_age}" if self.turning_age else ""
        if self.is_today:
            return f"🎂 {self.display_name}{age} — happy birthday!"
        return f"🎂 {self.display_name}{age} in {self.days_until}d"


@dataclass
class GroupBanner:
    """Group birthday banner for a group of ANY size (no 32-member cap)."""

    tenant_id: str
    group_id: str
    on_date: date
    group_size: int
    entries: list[BannerEntry] = field(default_factory=list)

    @property
    def has_birthdays(self) -> bool:
        return bool(self.entries)

    def text(self) -> str:
        if not self.entries:
            return ""
        return "\n".join(e.text() for e in self.entries)


@dataclass
class ScheduledWish:
    """A durable, exactly-once-per-occurrence birthday wish."""

    wish_id: str
    tenant_id: str
    contact_id: str
    sender_id: str
    occurrence: date           # the observed birthday date it belongs to
    send_at: datetime          # timezone-aware
    message: str
    channel: str = "dm"        # dm | group:<id> | platform-specific route
    include_cake_sticker: bool = False
    status: WishStatus = WishStatus.PENDING
    attempts: int = 0
    created_at: datetime | None = None
    sent_at: datetime | None = None
    last_error: str = ""

    def __post_init__(self) -> None:
        for _name in ("wish_id", "tenant_id", "contact_id", "sender_id",
                      "message", "channel", "last_error"):
            if not isinstance(getattr(self, _name), str):
                raise ValueError(f"{_name} must be a string")
        for _name in ("wish_id", "tenant_id", "contact_id", "sender_id",
                      "channel"):
            if not getattr(self, _name).strip():
                raise ValueError(f"{_name} must be non-blank")
        if not isinstance(self.occurrence, date) or isinstance(
                self.occurrence, datetime):
            raise ValueError("occurrence must be a date")
        if not isinstance(self.send_at, datetime) or self.send_at.tzinfo is None:
            raise ValueError("send_at must be timezone-aware")
        _require_bool(self.include_cake_sticker, "include_cake_sticker")
        if isinstance(self.attempts, bool) or not isinstance(self.attempts, int) or self.attempts < 0:
            raise ValueError("attempts must be a non-negative integer")
        try:
            if not isinstance(self.status, WishStatus):
                self.status = WishStatus(self.status)
        except (TypeError, ValueError):
            raise ValueError("invalid wish status") from None

    @property
    def idempotency_key(self) -> str:
        # Exactly-once scope: one wish per sender -> person -> occurrence
        # -> channel. Re-scheduling the same thing returns the same row.
        return (
            f"{self.tenant_id}|{self.sender_id}|{self.contact_id}"
            f"|{self.occurrence.isoformat()}|{self.channel}"
        )


MILESTONE_AGES = frozenset({1, 13, 16, 18, 21, 25, 30, 40, 50, 60, 70, 80, 90, 100})
