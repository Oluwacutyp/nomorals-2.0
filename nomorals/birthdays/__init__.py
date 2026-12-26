"""Birthdays department (wave 25): consent-first birthday reminders,
group banners for every group size, scheduled wishes, cake hooks.

Surpasses WhatsApp's reported birthday reminders (WABetaInfo beta teardown,
reportedly Dec 2026; group banner capped at <=32 members there). See
git history.
"""
from .intents import (
    COMMANDS,
    CommandSpec,
    Intent,
    cake_reaction_intent,
    cake_sticker_intent,
    declared_commands,
    parse_command,
)
from .models import (
    BannerEntry,
    BirthdayContact,
    BirthdayDate,
    BirthdaySource,
    ConsentState,
    GroupBanner,
    LeapDayPolicy,
    Reminder,
    ReminderPreference,
    ScheduledWish,
    WishStatus,
)
from .query import (
    BIRTHDAYS_QUERY_ACTIONS,
    birthdays_is_write,
    birthdays_query,
    format_birthdays_query,
)
from .radar_sources import RADAR_SOURCES, RadarSourceDescriptor, radar_source_descriptors
from .service import BirthdayService
from .store import BirthdayStore, default_db_path
from .transport import BirthdayTransport, FakeTransport, OutboundMessage

__all__ = [
    "BIRTHDAYS_QUERY_ACTIONS", "COMMANDS", "RADAR_SOURCES", "BannerEntry", "BirthdayContact",
    "BirthdayDate", "BirthdayService", "BirthdaySource", "BirthdayStore",
    "BirthdayTransport", "CommandSpec", "ConsentState", "FakeTransport",
    "GroupBanner", "Intent", "LeapDayPolicy", "OutboundMessage",
    "RadarSourceDescriptor", "Reminder", "ReminderPreference",
    "ScheduledWish", "WishStatus", "birthdays_is_write", "birthdays_query", "cake_reaction_intent",
    "cake_sticker_intent", "declared_commands", "default_db_path", "format_birthdays_query",
    "parse_command", "radar_source_descriptors",
]
