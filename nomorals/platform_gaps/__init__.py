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

Wave 33 adds the last 11 gap rows in ``remaining`` (passkey
guidance/attestation, persona avatar equivalent; live-story and
monoforum recognition + triage, Passport scope/intake, voice-chat
recognition/plans; stage instances + request-to-speak, message-
effect recognition/equivalent, quests/orbs ledger, Family Center
guidance, Clyde recognition/Devon routing), with ``RADAR_WATCH``
naming the radar watch + live proof owed per row.

Wave 35 adds ``top_partial``: the top ten partial rows whose native
leg is code-completable on both sides (voice status, invite links;
dice, spoiler, Mini Apps, webhook; embeds, polls, threads, voice
messages), promoted to ``implemented`` under the catalog's own
definition (code path exists, wired over the pool); live proof
stays named per row.  Equivalent/recognition/guidance rows stay
``partial`` however complete the Devon side is.

Wave 36 adds ``next_partial``: the next ten partial rows
(channel stats, block/report; Stars payments, fiat payments,
business connection, Premium gift; stickers/emoji, forward,
presence/status, history/search) wired code-side over fake-able
transports and kept honestly ``partial`` -- each row names the
leg code alone cannot close.

Wave 37 adds ``deeper_partial``: the next ten department-less
partial rows (sticker maker, view-once receive, broadcast lists,
voice transcription; gifts, boosts, TTL media, translation;
voice transcription, new-member welcome), same honest-partial
law, tenant-sealed ledgers/guards, and registers both wave-36
and wave-37 rows in the transport-seams ``GAP_WIRING`` pool with
bridge-verb translation for the new ``wa.*`` verbs.

Wave 38 adds ``further_partial``: the last ten department-less
partial rows (interactive lists/buttons with ack learning,
reminders, AI summary/translate; voice transcription, profile,
privacy split, giveaways, collectible watch; spoiler/silent
markdown), same honest-partial law, registered in GAP_WIRING.

Wave 39 adds ``unverified_partial``: the catalog's last eight
``unverified`` rows (sticker reactions, poll multi-select, HD
media, usernames, encrypted backup; two-step, livestreams,
newer platform bets) move to honest ``partial`` -- unverified
is now zero.  Account-security surfaces are owner-guided and
refuse owner secrets unread.

Wave 44 adds ``wave44_partial``: twelve more partial rows
complete their missing leg (render/STT/LLM/userbot/media/RTMP/
Fragment injected legs, conversion + valuation ledgers) and
promote under the wave-40/43 law; guidance/recognition rows
stay partial by name.

Wave 45 adds ``wave45_partial``: ten of the last eighteen
partials complete their missing code leg (annotation/persona
render, channel-stats snapshots + insights leg, verified
payment-evidence intake, username claim leg, live-story leg,
monoforum intake/routing, reviewed Devon fact-check labels,
message-effect leg, Devon AI mention lifecycle) and promote;
the eight owner-client/account-surface rows stay partial.

Nothing here is live-proofed.
"""
from .common import Call, FakeTransport, GapError, GapTransport, redact
from .deeper_partial import (
                          DEEPER_FEATURES,
                          DEEPER_WIRING,
                          DeeperServices,
                          DiscordDeeperService,
                          TelegramDeeperService,
                          WhatsAppDeeperService,
                          build_deeper_services,
                          parse_available_gift,
                          parse_chat_boost,
                          parse_received_gift,
                          parse_voice_message,
                          validate_sticker_pack,
                          welcome_copy,
)
from .discord_bot import (
                          CHANNEL_TYPES,
                          PERMISSIONS,
                          CommandOption,
                          ComponentRow,
                          DiscordBotRoute,
                          SlashCommand,
                          button,
                          compute_permissions,
                          entity_select_menu,
                          modal,
                          permission_bits,
                          select_menu,
)
from .discord_more import (
                          BOOST_PERKS,
                          DiscordExtendedGapService,
                          parse_boost_state,
                          parse_clip,
                          parse_profile_decorations,
                          parse_super_reaction,
)
from .further_partial import (
                          FURTHER_FEATURES,
                          FURTHER_WIRING,
                          DiscordFurtherService,
                          FurtherServices,
                          TelegramFurtherService,
                          WhatsAppFurtherService,
                          build_further_services,
                          compose_discord_markdown,
                          parse_collectible,
                          parse_giveaway,
                          parse_privacy_rules,
                          validate_buttons,
                          validate_list_message,
)
from .next_partial import (
                          NEXT_FEATURES,
                          NEXT_WIRING,
                          DiscordNextService,
                          NextServices,
                          TelegramNextService,
                          WhatsAppNextService,
                          build_next_services,
                          custom_emoji_markup,
                          parse_business_connection,
                          parse_channel_stats,
                          parse_custom_emoji_markup,
                          parse_forward_snapshot,
                          parse_presence_update,
                          parse_search_results,
                          parse_star_transaction,
                          parse_sticker_items,
                          parse_successful_payment,
                          presence_payload,
)
from .remaining import (
                          FAMILY_CENTER_CHECKS,
                          PASSKEY_CHECKS,
                          PASSPORT_SCOPES,
                          RADAR_WATCH,
                          REMAINING_FEATURES,
                          DiscordRemainingGapService,
                          TelegramRemainingGapService,
                          WhatsAppRemainingGapService,
                          parse_avatar_message,
                          parse_clyde_message,
                          parse_live_story,
                          parse_message_effect,
                          parse_monoforum_chat,
                          parse_passport_data,
                          parse_quest_payload,
                          parse_voice_chat_event,
                          parse_voice_stage_channel,
)
from .telegram import (
                          Checklist,
                          DeepLink,
                          LinkPreviewOptions,
                          TelegramGapService,
                          build_deep_link,
                          build_startapp_link,
                          parse_deep_link,
                          parse_start_payload,
                          verify_login_widget,
)
from .telegram_more import (
                          REWRITE_STYLES,
                          ProxyLink,
                          TelegramExtendedGapService,
                          build_proxy_link,
                          parse_collectible_gift,
                          parse_fact_check,
                          parse_proxy_link,
)
from .top_partial import (
                          PROMOTED_FEATURES,
                          DiscordTopService,
                          Embed,
                          TelegramTopService,
                          WhatsAppTopService,
                          parse_dice,
                          parse_embed,
                          parse_invite_code,
                          parse_poll,
                          parse_thread,
                          parse_voice_message,
                          parse_voice_status,
                          verify_webapp_init_data,
)
from .unverified_partial import (
                          NEWER_BETS,
                          UNVERIFIED_FEATURES,
                          UNVERIFIED_WIRING,
                          TelegramUnverifiedService,
                          UnverifiedServices,
                          WhatsAppUnverifiedService,
                          audit_jid_assumptions,
                          build_unverified_services,
                          hd_media_plan,
                          parse_live_stream,
                          parse_poll_vote,
                          parse_sticker_reaction,
                          parse_two_step_status,
                          validate_poll_spec,
                          validate_wa_username,
)
from .wave44_partial import (
                          WAVE44_FEATURES,
                          DiscordWave44Service,
                          TelegramWave44Service,
                          WhatsAppWave44Service,
                          build_wave44_services,
                          parse_status_music,
                          parse_sticker_pack_message,
                          parse_view_once_message,
)
from .wave45_partial import (
                          WAVE45_FEATURES,
                          WAVE45_STILL_PARTIAL,
                          DiscordWave45Service,
                          TelegramWave45Service,
                          WhatsAppWave45Service,
                          build_wave45_services,
                          parse_channel_insights,
                          parse_monoforum_update,
)
from .whatsapp import (
                          BusinessAutomation,
                          Cart,
                          GroupEvent,
                          LiveLocationSession,
                          Order,
                          SavedReply,
                          WhatsAppGapService,
                          voice_speed_plan,
)
from .whatsapp_more import (
                          Annotation,
                          ChannelTier,
                          CollagePlan,
                          CtwaReferral,
                          FlowMessage,
                          FormField,
                          FormSession,
                          Subscription,
                          WhatsAppExtendedGapService,
                          parse_ctwa_referral,
                          parse_flow_response,
)

__all__ = [n for n in dir() if not n.startswith("_")]
