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

Wave 32 adds the remaining feasible rows in ``whatsapp_more`` /
``telegram_more`` / ``discord_more`` (status collage/music,
annotations, channel gating, Flows, CTWA intake, chat lock; paid
media/reactions, gifts, games, MTProto proxy, affiliate ledger,
fact-check recognition, AI-editor equivalent; super reactions,
soundboard, activities, onboarding/welcome, discovery, boosts,
decorations, clips), wired code-side over the transport-seams pool.

Nothing here is live-proofed; the parity catalog marks these rows
``partial`` until that leg lands.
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
from .discord_more import (BOOST_PERKS, DiscordExtendedGapService,
                           parse_boost_state, parse_clip,
                           parse_profile_decorations,
                           parse_super_reaction)
from .telegram_more import (REWRITE_STYLES, ProxyLink,
                            TelegramExtendedGapService,
                            build_proxy_link, parse_collectible_gift,
                            parse_fact_check, parse_proxy_link)
from .whatsapp import (BusinessAutomation, Cart, GroupEvent,
                       LiveLocationSession, Order, SavedReply,
                       WhatsAppGapService, voice_speed_plan)
from .whatsapp_more import (Annotation, ChannelTier, CollagePlan,
                            CtwaReferral, FlowMessage, FormField,
                            FormSession, Subscription,
                            WhatsAppExtendedGapService,
                            parse_ctwa_referral, parse_flow_response)

__all__ = [n for n in dir() if not n.startswith("_")]
