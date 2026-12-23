"""nomorals.platform_gaps — wave-26 platform-gap departments.

Top feasible WhatsApp / Telegram / Discord gaps from the wave-25
parity catalog, implemented code-side over a fake-able transport:
WhatsApp business quick replies + away/greeting automation, live
location, group events, catalog cart/orders, voice-note speed;
Telegram checklists, message effects, link-preview control, deep
links, protected content, Login widget, suggested posts; and the
Discord bot-account route (slash/autocomplete/context-menu,
components, AutoMod, audit log, roles/overwrites, pinned, webhooks,
invites/slowmode, scheduled events, forum/media channels).

Nothing here is wired into the live adapters or live-proofed; the
parity catalog marks these rows ``partial`` until that leg lands.
"""
from .common import Call, FakeTransport, GapError, GapTransport, redact
from .discord_bot import (CHANNEL_TYPES, PERMISSIONS, CommandOption,
                          ComponentRow, DiscordBotRoute, SlashCommand,
                          button, compute_permissions, modal,
                          permission_bits, select_menu)
from .telegram import (Checklist, DeepLink, LinkPreviewOptions,
                       TelegramGapService, build_deep_link,
                       build_startapp_link, parse_deep_link,
                       parse_start_payload, verify_login_widget)
from .whatsapp import (BusinessAutomation, Cart, GroupEvent,
                       LiveLocationSession, Order, SavedReply,
                       WhatsAppGapService, voice_speed_plan)

__all__ = [n for n in dir() if not n.startswith("_")]
