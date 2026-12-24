"""Platform feature-parity audit organ (wave 25, builder C).

Devon vs the platforms themselves: WhatsApp native / Baileys /
whatsmeow / best-in-class WhatsApp bots, Telegram Bot API / MTProto /
userbot, and Discord (native + bot platform).  This is the *external*
catalog — what the platform offers and whether Devon can do it — and
complements ``social/chat/parity.py`` (the *internal* command x
surface matrix) and ``producers.PlatformMatrixProducer`` (heuristic
capability x surface token scan).  Neither of those names the native
feature set; this organ does, feature by feature.

Honesty rules, enforced by construction:

* Every row carries an ``evidence`` pointer: ``module:symbol`` when
  grep found an implementation, or the literal ``none found``.
  Evidence is grep-based (adapter method / token presence), NOT live
  proof — ``implemented`` means "code path exists", and the remedy
  column says live proof is still owed where that matters.
* ``unverified`` rows are features whose platform existence, route
  availability, or Devon coverage could not be settled by grep
  (newer/rolling platform features, ambiguous tokens).  They are
  named, never silently dropped or upgraded.
* ``platform-limited`` means the routes Devon actually runs cannot
  express the feature (e.g. Discord slash commands need a bot
  account; Devon runs a user client).  The remedy names the route
  change that would lift it — absence of precedent is not a limit,
  but a route shape is a fact until changed.
* Each row carries a ``probe`` regex + files so the catalog can
  re-verify itself against the tree (:func:`verify_evidence`):
  an implemented/partial row whose probe vanished, or a gap row
  whose probe appeared, is reported as drift for a human/agent to
  re-judge.  The catalog never auto-upgrades its own verdicts.

Outputs: machine-readable catalog (:func:`catalog_dict`), counts
(:func:`counts`), a gap report (:func:`gap_report` /
:func:`render_markdown`), radar ``Signal`` emission for gaps in the
existing producer shape (:func:`signals_for_gaps`,
:class:`PlatformParityProducer`), and a CLI
(``python -m nomorals.tech_radar.platform_parity``).

Layering: imports ``.models`` only; no adapter/runtime/network
imports, so the organ stands alone and can run in an idle slice.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from collections import Counter
from dataclasses import asdict, dataclass, replace
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from .models import Maturity, Signal, SignalKind

__all__ = [
    "ParityStatus", "Feature", "CATALOG", "catalog", "catalog_dict",
    "counts", "gap_report", "render_markdown", "signals_for_gaps",
    "verify_evidence", "audit", "ParityAudit", "PlatformParityProducer",
    "PARKED_ROUTES", "parked_routes",
    "main",
]

W = "nomorals/social/chat/whatsapp.py"
T = "nomorals/social/chat/telegram.py"
D = "nomorals/social/chat/discord.py"
C = "nomorals/social/chat/control.py"
G = "nomorals/social/chat/gateway.py"
SP = "nomorals/social/chat/sticker_packs.py"
GB = "nomorals/social/chat/group_broadcast.py"
WC = "nomorals/social/chat/whatsapp_communities.py"
LE = "nomorals/social/chat/live_edit.py"
PL = "nomorals/social/chat/platform_limits.py"

_DEFAULT_FILES = {"whatsapp": (W,), "telegram": (T,), "discord": (D,)}


class ParityStatus(str, Enum):
    IMPLEMENTED = "implemented"        # adapter code path found by grep
    PARTIAL = "partial"                # receive-only / one route / degraded
    GAP = "gap"                        # platform has it, Devon does not
    PLATFORM_LIMITED = "platform-limited"  # current routes cannot express it
    UNVERIFIED = "unverified"          # grep could not settle it; named


_PRIORITY = {ParityStatus.GAP: 3, ParityStatus.PARTIAL: 2,
             ParityStatus.UNVERIFIED: 2, ParityStatus.PLATFORM_LIMITED: 1,
             ParityStatus.IMPLEMENTED: 0}


@dataclass(frozen=True)
class Feature:
    """One native platform feature vs Devon's coverage of it."""

    id: str
    platform: str            # whatsapp | telegram | discord
    feature: str
    routes: str              # routes that can express it / Devon runs
    benchmark: str           # native / library / best-bot reference
    status: ParityStatus
    evidence: str            # "module:symbol" or "none found ..."
    remedy: str              # next step; for implemented, live proof owed
    probe: str               # regex re-checked by verify_evidence
    probe_files: tuple[str, ...] = ()

    @property
    def priority(self) -> int:
        return _PRIORITY[self.status]

    def files(self) -> tuple[str, ...]:
        return self.probe_files or _DEFAULT_FILES[self.platform]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        d["priority"] = self.priority
        d["probe_files"] = list(self.files())
        return d


def _f(fid, platform, feature, routes, benchmark, status, evidence,
       remedy, probe, files=()):
    return Feature(fid, platform, feature, routes, benchmark,
                   ParityStatus(status), evidence, remedy, probe,
                   tuple(files))


_LIVE = "live-proof on deployment (grep evidence only); keep probe green"
_WA_BRIDGE = "native app; Baileys + whatsmeow bridges"
_WA_BIZ = "WhatsApp Business native; Baileys/whatsmeow app-state"
_TG_BOTH = "Telegram native; Bot API + MTProto userbot"
_TG_BOT = "Telegram native; Bot API"
_TG_USER = "Telegram native; MTProto userbot"
_DC_BOT = "Discord native; bot platform (gateway/API)"
_DC_USER = "Discord native; user client"

_ROWS: list[Feature] = [
    # ---------------------------------------------------- WhatsApp
    _f("wa.status_post", "whatsapp", "Status post (text/media)",
       "Baileys/whatsmeow status@broadcast", _WA_BRIDGE, "implemented",
       f"{W}:send_status", _LIVE, r"def send_status"),
    _f("wa.status_group", "whatsapp", "Group status",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:send_group_status", _LIVE, r"def send_group_status"),
    _f("wa.status_audience", "whatsapp", "Status audience/privacy picker",
       "Baileys/whatsmeow app-state", _WA_BRIDGE, "implemented",
       f"{W}:status_audience/set_status_audience", _LIVE,
       r"def (status_audience|set_status_audience)"),
    _f("wa.status_viewers", "whatsapp", "Status viewers list",
       "Baileys/whatsmeow receipts", _WA_BRIDGE, "implemented",
       f"{W}:status_viewers", _LIVE, r"def status_viewers"),
    _f("wa.status_reactions", "whatsapp", "Status emoji reactions",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:react_status", _LIVE, r"def react_status"),
    _f("wa.status_2x", "whatsapp", "Status video 2x playback speed",
       "native viewer only", "WhatsApp native viewer",
       "platform-limited",
       "none found (playback_speed/speed_up absent in adapter)",
       "viewer-side control; bridges cannot set recipient playback. "
       "Devon equivalent: re-encode a sped copy on request",
       r"playback_speed|speed_up"),
    _f("wa.status_music_collage", "whatsapp",
       "Status music / photo collage / layout templates",
       "native composer; bridge media send", "WhatsApp native composer",
       "partial", "nomorals/platform_gaps/whatsapp_more.py:collage_plan/send_collage_status (status collage/music compose plan)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; render leg execution + bridge status_send acceptance live",
       r"collage_plan|send_collage_status", ('nomorals/platform_gaps/whatsapp_more.py',)),
    _f("wa.status_voice", "whatsapp", "Voice status",
       "Baileys/whatsmeow audio status", _WA_BRIDGE, "implemented",
       "nomorals/platform_gaps/top_partial.py:send_voice_status/parse_voice_status (explicit ptt status_send + recognition)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: voice status_send render on both bridges",
       r"send_voice_status|parse_voice_status", ('nomorals/platform_gaps/top_partial.py',)),
    _f("wa.sticker_send", "whatsapp", "Sticker send (incl. sound stickers)",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:send_media sticker kind + sound-sticker audio; {SP}",
       _LIVE, r"sound sticker|sound-sticker"),
    _f("wa.sticker_maker", "whatsapp", "Sticker maker / pack creation",
       "Devon-side conversion; bridge send", "native sticker maker; "
       "best bots (/sticker converters)", "partial",
       f"{SP}:sticker packs; /sticker reply-media command",
       "parity-check pack metadata (publisher, tray icon, animated) "
       "against native maker output",
       r"sticker_pack|send_sticker", (SP,)),
    _f("wa.sticker_reactions", "whatsapp",
       "Sticker reactions (react with a sticker)",
       "Baileys/whatsmeow reaction shape (unprobed)", "WhatsApp native (rolling); best bots",
       "partial",
       "nomorals/platform_gaps/unverified_partial.py:send_sticker_reaction/parse_sticker_reaction (shape_unverified bridge cmd)",
       "wave39 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; sticker reaction send + intake per bridge/account",
       r"send_sticker_reaction|parse_sticker_reaction", ('nomorals/platform_gaps/unverified_partial.py',)),
    _f("wa.sticker_annotations", "whatsapp",
       "Sticker/text annotations on status & media",
       "native composer; bridge media send", "WhatsApp native composer",
       "partial", "nomorals/platform_gaps/whatsapp_more.py:Annotation/annotation_plan/send_annotated_media (sticker_annotations)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; render leg + live send; native annotation metadata still unverified",
       r"annotation_plan|send_annotated_media", ('nomorals/platform_gaps/whatsapp_more.py',)),
    _f("wa.channels", "whatsapp", "Channels/newsletters (create, follow, "
       "post, react, invite resolve)",
       "Baileys/whatsmeow newsletter", _WA_BRIDGE, "implemented",
       f"{W}:channel_create/channel_post/channel_react/channel_follow",
       _LIVE, r"def channel_(create|post|react|follow)"),
    _f("wa.channel_stats", "whatsapp", "Channel analytics/insights",
       "native admin insights; bridge metadata", "WhatsApp native",
       "partial", f"{W}:channel_info (no analytics surface)",
       "expose follower/view counts the bridges return; label what "
       "native insights show that bridges cannot",
       r"def channel_info"),
    _f("wa.channel_monetization", "whatsapp",
       "Channel subscriptions / status ads monetization",
       "native business surfaces", "WhatsApp native (rolling)",
       "partial", "nomorals/platform_gaps/whatsapp_more.py:ChannelTier/grant_subscription/entitlement (Devon paid channel gating, native=False)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; native subscription route watch; payment-evidence intake wiring",
       r"grant_subscription|ChannelTier", ('nomorals/platform_gaps/whatsapp_more.py',)),
    _f("wa.communities", "whatsapp",
       "Communities (create, link groups, members, settings)",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:community_create/community_link_group; {WC}", _LIVE,
       r"def community_(create|link_group|broadcast)"),
    _f("wa.community_broadcast", "whatsapp",
       "Community announcement broadcast",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:community_broadcast", _LIVE, r"def community_broadcast"),
    _f("wa.polls", "whatsapp", "Polls (create + results)",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:send_poll/poll_results", _LIVE, r"def send_poll"),
    _f("wa.poll_multiselect", "whatsapp", "Poll multi-select / option media",
       "Baileys/whatsmeow poll shape", _WA_BRIDGE, "partial",
       "nomorals/platform_gaps/unverified_partial.py:validate_poll_spec/send_poll/record_poll_vote (exact selectable_count; option-media refused by name)",
       "wave39 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; multi-select round-trip + tally live; option-media bridge shape probe",
       r"validate_poll_spec|selectable_count", ('nomorals/platform_gaps/unverified_partial.py',)),
    _f("wa.view_once_send", "whatsapp", "View-once media send",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:send_view_once", _LIVE, r"def send_view_once"),
    _f("wa.view_once_receive", "whatsapp",
       "View-once receive handling (open-once semantics)",
       "Baileys/whatsmeow inbound", _WA_BRIDGE, "partial",
       f"{W} view-once tokens; {G} view-once handling",
       "audit that received view-once media is never persisted/"
       "re-forwarded beyond the one open; live-proof both bridges",
       r"view.?once|viewOnce", (W, G)),
    _f("wa.edits", "whatsapp", "Message edits (own, time-windowed)",
       "Baileys/whatsmeow edit commands", _WA_BRIDGE, "implemented",
       f"{W}:edit_message/edit_progress; {PL} text-edit scope", _LIVE,
       r"def edit_message"),
    _f("wa.reactions", "whatsapp", "Message reactions",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:react/react_message", _LIVE, r"def react(_message)?\b"),
    _f("wa.list_messages", "whatsapp", "List messages (interactive lists)",
       "Baileys/whatsmeow interactive", _WA_BRIDGE, "partial",
       f"{W}:buttons form 'list' with learned fallback (rendering "
       "unverified per account)",
       "live-proof list rendering + tap return per bridge/account; "
       "keep text fallback honest",
       r"quick_reply|interactive"),
    _f("wa.buttons", "whatsapp",
       "Buttons (NativeFlow quick-reply / CTA)",
       "Baileys/whatsmeow interactive", _WA_BRIDGE, "partial",
       f"{W}:NativeFlow quick_reply form, unacked-interactive learning",
       "same live-proof as lists; CTA url/call/copy-code variants "
       "named separately once probed",
       r"quick_reply"),
    _f("wa.business_catalog", "whatsapp",
       "Business catalog (read/create/update/delete products)",
       "Baileys/whatsmeow catalog", _WA_BIZ, "implemented",
       f"{W}:get_catalog/create_product/update_product/delete_product",
       _LIVE, r"def (get_catalog|create_product)"),
    _f("wa.business_labels", "whatsapp",
       "Business labels (definitions, chat + message labels)",
       "whatsmeow app-state / Baileys addLabel", _WA_BIZ, "implemented",
       f"{W}:get_labels/edit_label/label_chat/label_message", _LIVE,
       r"def (get_labels|edit_label|label_chat)"),
    _f('wa.business_quick_replies', 'whatsapp', 'Business quick replies (saved replies)',
       'app-state quickReplies', 'WhatsApp Business native; Baileys/whatsmeow app-state', "partial",
       'nomorals/platform_gaps/whatsapp.py:WhatsAppGapService.create_saved_reply/send_saved_reply/quick_replies_sync_payload',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; prove app-state quickReplies sync on bridges',
       r'quickReplies|saved_repl', ('nomorals/platform_gaps/whatsapp.py',)),
    _f('wa.business_away_greeting', 'whatsapp', 'Away / greeting messages (business automation)',
       'app-state business automation', 'WhatsApp Business native; Baileys/whatsmeow app-state', "partial",
       'nomorals/platform_gaps/whatsapp.py:BusinessAutomation/decide_auto_reply/handle_inbound (away_message/greeting_message)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; prove app-state automation sync vs Devon-side auto-reply label',
       r'away_message|greeting_message', ('nomorals/platform_gaps/whatsapp.py',)),
    _f('wa.catalog_cart_orders', 'whatsapp', 'Catalog cart / orders',
       'native commerce; bridge order messages', 'WhatsApp Business native; Baileys/whatsmeow app-state', "partial",
       'nomorals/platform_gaps/whatsapp.py:Cart/checkout_cart/parse_order_message (order_message)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; probe bridge order-message receive/send live',
       r'order_message|send_cart|cart_message', ('nomorals/platform_gaps/whatsapp.py',)),
    _f("wa.flows", "whatsapp", "WhatsApp Flows (in-chat forms)",
       "Cloud API / native flow messages", "WhatsApp Business platform",
       "partial", "nomorals/platform_gaps/whatsapp_more.py:FlowMessage.cloud_payload/send_flow/parse_flow_response + FormSession fallback (whatsapp_flow)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; Cloud number provisioning + live flow round-trip; bridges refuse flow verb by name",
       r"FlowMessage|parse_flow_response", ('nomorals/platform_gaps/whatsapp_more.py',)),
    _f("wa.template_messages", "whatsapp",
       "Template messages (24h-window re-engagement)",
       "Cloud API only", "WhatsApp Business platform (Cloud API)",
       "platform-limited",
       "none found; Devon runs Baileys/whatsmeow, not Cloud API",
       "add a Cloud API route for business numbers if template "
       "reach is wanted; companion bridges cannot express it",
       r"template_message|message_template"),
    _f("wa.click_to_whatsapp_ads", "whatsapp", "Click-to-WhatsApp ads",
       "Meta ads + Cloud API", "Meta business platform",
       "partial", "nomorals/platform_gaps/whatsapp_more.py:parse_ctwa_referral/record_first_contact/attribution_funnel (click_to_whatsapp/ctwa)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live CTWA first-message referral proof; ads-side surface remains Meta",
       r"parse_ctwa_referral|record_first_contact", ('nomorals/platform_gaps/whatsapp_more.py',)),
    _f("wa.broadcast_lists", "whatsapp", "Broadcast lists",
       "Baileys/whatsmeow broadcast JIDs", _WA_BRIDGE, "partial",
       f"{W}:community_broadcast; {GB}:run_owner_broadcast "
       "(group fan-out, not native broadcast lists)",
       "probe native broadcast-list create/send on both bridges; "
       "keep fan-out labelled until then",
       r"def community_broadcast"),
    _f("wa.disappearing", "whatsapp", "Disappearing messages timer",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:set_disappearing", _LIVE, r"def set_disappearing"),
    _f("wa.pinned", "whatsapp", "Pinned messages",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:admin_pin/admin_unpin", _LIVE, r"def admin_pin"),
    _f("wa.starred", "whatsapp", "Starred messages",
       "Baileys/whatsmeow app-state", _WA_BRIDGE, "implemented",
       f"{W}:star_message", _LIVE, r"def star_message"),
    _f('wa.voice_speed', 'whatsapp', 'Voice-note playback speed (1.5x/2x)',
       'native viewer; Devon re-encode', 'WhatsApp native viewer', "partial",
       'nomorals/platform_gaps/whatsapp.py:voice_speed_plan (atempo re-encode plan)',
       'wave26 code-side (fake transport, not live-wired); wire into adapter + live-proof; run re-encode leg on a real voice note',
       r'voice.{0,20}speed|playback.?speed|atempo', ('nomorals/platform_gaps/whatsapp.py',)),
    _f("wa.voice_transcription", "whatsapp", "Voice-note transcription",
       "native (rolling) / Devon STT", "WhatsApp native; best bots",
       "partial", f"{C}:/stt + /vnote transcripts (Devon-side)",
       "surface transcript inline on voice-note receipt like native; "
       "label Devon STT vs native",
       r"transcri", (C,)),
    _f("wa.voice_notes", "whatsapp", "Voice notes (PTT)",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:send_voice", _LIVE, r"def send_voice"),
    _f("wa.video_notes", "whatsapp", "Video notes (round video)",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:send_video_note", _LIVE, r"def send_video_note"),
    _f("wa.hd_media", "whatsapp", "HD photo/video send",
       "Baileys/whatsmeow media quality", _WA_BRIDGE, "partial",
       "nomorals/platform_gaps/unverified_partial.py:hd_media_plan/send_hd_media (re-encode never labelled HD; original beyond envelope as document)",
       "wave39 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; HD send per bridge, recipient-side resolution proof",
       r"hd_media_plan|send_hd_media", ('nomorals/platform_gaps/unverified_partial.py',)),
    _f("wa.location", "whatsapp", "Location / venue send",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:send_location/send_venue", _LIVE, r"def send_location"),
    _f('wa.live_location', 'whatsapp', 'Live location sharing',
       'Baileys/whatsmeow live-location messages', 'native app; Baileys + whatsmeow bridges', "partial",
       'nomorals/platform_gaps/whatsapp.py:start_live_location/update_live_location/stop_live_location',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; probe bridge live-location send/update/stop live',
       r'live_location', ('nomorals/platform_gaps/whatsapp.py',)),
    _f("wa.contact_card", "whatsapp", "Contact card (vCard) send",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:send_contact", _LIVE, r"def send_contact"),
    _f("wa.forward", "whatsapp", "Forward messages",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:forward_message", _LIVE, r"def forward_message"),
    _f("wa.quote_reply", "whatsapp", "Quote replies",
       "Baileys/whatsmeow quoted", _WA_BRIDGE, "implemented",
       f"{W} quoted-message handling throughout send path", _LIVE,
       r"quoted"),
    _f("wa.mention_all", "whatsapp", "Mention/tag all group members",
       "bridge mentions array", "best WhatsApp bots (tagall)",
       "implemented",
       f"{W} mentions payload (/tagall + hidetag: bridges attach "
       "JIDs as the message mention set)", _LIVE,
       r"tagall|hidetag"),
    _f("wa.admin", "whatsapp",
       "Group admin (promote/demote/ban/restrict/delete)",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:admin_promote/admin_ban/admin_restrict/admin_delete",
       _LIVE, r"def admin_(promote|ban|restrict)"),
    _f("wa.invite_links", "whatsapp", "Group invite links (create/revoke)",
       "Baileys/whatsmeow invite code", _WA_BRIDGE, "implemented",
       "nomorals/platform_gaps/top_partial.py:fetch_invite_link/revoke_invite_link/join_via_invite (group_info fetch + revoke-reissue + join)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: group_info/revoke/join on both bridges",
       r"fetch_invite_link|revoke_invite_link|join_via_invite", ('nomorals/platform_gaps/top_partial.py',)),
    _f("wa.join_requests", "whatsapp",
       "Join requests / membership approval",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:admin_join_requests/admin_join_request/"
       "group_join_approval", _LIVE, r"def admin_join_request"),
    _f("wa.group_settings", "whatsapp",
       "Group settings (announce-only, edit-info, add-member mode)",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:group_set_settings/group_member_add_mode", _LIVE,
       r"def group_set_settings"),
    _f('wa.group_events', 'whatsapp', 'Group events (create/RSVP)',
       'native event messages; bridge shape unknown', 'WhatsApp native', "partial",
       'nomorals/platform_gaps/whatsapp.py:create_event/rsvp_event/cancel_event (event_message)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; probe bridge event-message shape live',
       r'group_event|event_message|create_event', ('nomorals/platform_gaps/whatsapp.py',)),
    _f("wa.profile", "whatsapp", "Profile name/about/photo",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:set_profile_name/set_about/set_profile_photo", _LIVE,
       r"def set_profile_(name|photo)"),
    _f("wa.privacy", "whatsapp", "Privacy settings (last seen, photo, about)",
       "Baileys/whatsmeow app-state", _WA_BRIDGE, "implemented",
       f"{W}:get_privacy/set_privacy", _LIVE, r"def (get|set)_privacy"),
    _f("wa.presence_typing", "whatsapp", "Presence / typing / recording",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:typing/set_presence", _LIVE, r"def (typing|set_presence)"),
    _f("wa.read_receipts", "whatsapp", "Read receipts / mark read",
       "Baileys/whatsmeow", _WA_BRIDGE, "implemented",
       f"{W}:mark_read/chat_mark_read", _LIVE, r"def mark_read"),
    _f("wa.archive_mute", "whatsapp", "Archive / mute chats",
       "Baileys/whatsmeow chat modify", _WA_BRIDGE, "implemented",
       f"{W}:chat_archive/chat_mute/chat_modify", _LIVE,
       r"def chat_(archive|mute|modify)"),
    _f("wa.block_report", "whatsapp", "Block / report contact",
       "Baileys/whatsmeow", _WA_BRIDGE, "partial",
       f"{W}:block_user (report path not separately named)",
       "probe bridge report-spam shape; name block vs report "
       "separately",
       r"def block_user"),
    _f("wa.calls", "whatsapp", "Voice/video calls (place/answer)",
       "native only; bridges see call signalling",
       "WhatsApp native", "platform-limited",
       f"{W}:reject_call only (no place/answer path)",
       "companion bridges cannot carry call media; Devon route = "
       "call awareness + reject + callback message, labelled",
       r"def reject_call"),
    _f("wa.chat_lock", "whatsapp", "Chat lock",
       "native app lock; app-state unknown", "WhatsApp native",
       "partial", "nomorals/platform_gaps/whatsapp_more.py:set_chat_lock/unlock_chat/chat_visible (Devon lock, native_chat_lock=False)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; app-state locked-chat sync probe; never claim native lock",
       r"set_chat_lock|chat_visible", ('nomorals/platform_gaps/whatsapp_more.py',)),
    _f("wa.usernames", "whatsapp", "Usernames (phone-number hiding)",
       "native rollout; bridge JID shape", "WhatsApp native (rolling)",
       "partial",
       "nomorals/platform_gaps/unverified_partial.py:validate_wa_username/audit_jid_assumptions/watch_username (claim route unbound, availability None)",
       "wave39 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; availability/claim probe when rollout lands; LID-only round-trip",
       r"validate_wa_username|audit_jid_assumptions", ('nomorals/platform_gaps/unverified_partial.py',)),
    _f("wa.passkeys", "whatsapp", "Passkey account protection",
       "native account surface", "WhatsApp native", "partial",
       "nomorals/platform_gaps/remaining.py:passkey_guidance/record_passkey_attestation (passkey guidance+hygiene, native_passkey_enrolled=False, verified=False)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; owner native setup proof; radar: bridge passkey-state exposure; never claim enrollment",
       r"passkey_guidance|record_passkey_attestation", ('nomorals/platform_gaps/remaining.py',)),
    _f("wa.avatar", "whatsapp", "Meta avatar / AI characters",
       "native Meta surfaces", "WhatsApp native", "partial",
       "nomorals/platform_gaps/remaining.py:register_persona/send_avatar_sticker/parse_avatar_message (Devon persona, native_avatar=False)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live avatar/Meta-AI intake shape + persona sticker bridge proof; radar: bridge avatar surface exposure",
       r"register_persona|send_avatar_sticker|parse_avatar_message", ('nomorals/platform_gaps/remaining.py',)),
    _f("wa.reminders", "whatsapp", "Message reminders",
       "native remind; Devon scheduler", "WhatsApp native (rolling)",
       "partial", f"{C} reminder commands (Devon-side)",
       "label Devon reminders vs native; probe native remind "
       "app-state sync",
       r"remind", (C,)),
    _f("wa.ai_summary_translate", "whatsapp",
       "AI message summaries / in-chat translation",
       "native Meta AI; Devon LLM", "WhatsApp native (rolling)",
       "partial", f"{C} translate/summary commands (Devon-side)",
       "surface inline like native where route allows; label "
       "Devon AI vs Meta AI",
       r"translat", (C,)),
    _f("wa.search", "whatsapp", "Message search (chat + global)",
       "bridge history search", _WA_BRIDGE, "implemented",
       f"{W}:search_messages/search_global", _LIVE,
       r"def search_(messages|global)"),
    _f("wa.linked_devices", "whatsapp",
       "Linked devices / companion pairing",
       "Baileys/whatsmeow companion", _WA_BRIDGE, "implemented",
       f"{W} bridge pairing/linked-device handling", _LIVE,
       r"linked_device|pairing"),
    _f("wa.encrypted_backup", "whatsapp",
       "End-to-end encrypted backup management",
       "native account surface", "WhatsApp native", "partial",
       "nomorals/platform_gaps/unverified_partial.py:backup_guidance/record_backup_attestation/restore_drill_plan (owner-guided, key refused unread, backup_exists None)",
       "wave39 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; owner attestation real account; bridge backup-state radar",
       r"record_backup_attestation|restore_drill_plan", ('nomorals/platform_gaps/unverified_partial.py',)),
]

_ROWS += [
    # ---------------------------------------------------- Telegram
    _f("tg.channels", "telegram", "Channels (post/edit/views/discussion)",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:forward_post/edit_post/channel_post_views/"
       "channel_discussion_link", _LIVE,
       r"def (edit_post|channel_post_views|channel_discussion_link)"),
    _f("tg.channel_stats", "telegram", "Channel broadcast statistics",
       "MTProto stats", _TG_USER, "implemented",
       f"{T}:channel_broadcast_stats", _LIVE,
       r"def channel_broadcast_stats"),
    _f("tg.forum_topics", "telegram", "Forum topics (create/edit, threads)",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:admin_forum_topic_create/admin_forum_topic_edit/"
       "message_thread_id routing", _LIVE,
       r"def admin_forum_topic_(create|edit)"),
    _f("tg.stories", "telegram", "Stories (post/view/react, user)",
       "MTProto; Bot API post_story", _TG_BOTH, "implemented",
       f"{T}:send_story/view_stories/react_to_story/post_story",
       _LIVE, r"def (send_story|react_to_story|post_story)"),
    _f("tg.channel_stories", "telegram", "Channel stories",
       "MTProto + Bot API", _TG_BOTH, "implemented",
       f"{T}:send_channel_story", _LIVE, r"def send_channel_story"),
    _f("tg.live_stories", "telegram", "Live stories / story livestreams",
       "MTProto live story shape", "Telegram native (newer)", "partial",
       "nomorals/platform_gaps/remaining.py:parse_live_story/announce_live_session (recognition + Devon live session, native_live_story=False)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; MTProto live-story constructor probe + intake shape proof; radar: Bot API live-story fields",
       r"parse_live_story|announce_live_session", ('nomorals/platform_gaps/remaining.py',)),
    _f("tg.mini_apps", "telegram", "Mini Apps (WebApp hosting/buttons)",
       "Bot API web_app buttons + hosted page", _TG_BOT, "implemented",
       "nomorals/platform_gaps/top_partial.py:send_webapp_button/set_webapp_menu_button/verify_webapp_init_data/answer_webapp_query (web_app + exact initData HMAC)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: web_app button + initData round-trip from a hosted Devon page",
       r"webapp|verify_webapp_init_data", ('nomorals/platform_gaps/top_partial.py',)),
    _f("tg.inline_keyboards", "telegram", "Inline keyboards + callbacks",
       "Bot API", _TG_BOT, "implemented",
       f"{T}:_inline_markup/_handle_callback (signed callback data)",
       _LIVE, r"def (_inline_markup|_handle_callback)"),
    _f("tg.reply_keyboards", "telegram", "Reply keyboards",
       "Bot API", _TG_BOT, "implemented",
       f"{T} reply_markup/reply_keyboard handling; {G} keyboard routing",
       _LIVE, r"reply_markup|reply_keyboard"),
    _f("tg.inline_mode", "telegram", "Inline mode queries",
       "Bot API", _TG_BOT, "implemented",
       f"{T}:_handle_inline_query", _LIVE, r"def _handle_inline_query"),
    _f("tg.polls_quiz", "telegram", "Polls & quizzes",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:send_poll/poll_options/channel_poll_results", _LIVE,
       r"def send_poll"),
    _f('tg.checklists', 'telegram', 'Checklists (to-do lists in chat)',
       'Bot API/MTProto checklist shape', 'Telegram native (newer)', "partial",
       'nomorals/platform_gaps/telegram.py:send_checklist/toggle_checklist_task (checklist)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live-proof Bot API checklist send/toggle',
       r'checklist', ('nomorals/platform_gaps/telegram.py',)),
    _f('tg.suggested_posts', 'telegram', 'Suggested posts (channel DMs)',
       'Bot API/MTProto suggested-post shape', 'Telegram native (newer)', "partial",
       'nomorals/platform_gaps/telegram.py:approve_suggested_post/decline_suggested_post (suggested_post)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live-proof accept/decline flow',
       r'suggested_post', ('nomorals/platform_gaps/telegram.py',)),
    _f("tg.direct_messages_channel", "telegram",
       "Direct-messages channel (monoforum)",
       "MTProto monoforum", "Telegram native (newer)", "partial",
       "nomorals/platform_gaps/remaining.py:parse_monoforum_chat/record_direct_message/reply_direct_message (triage queue, shape_unverified)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live monoforum intake + reply routing proof; radar: monoforum constructors/Bot API fields",
       r"parse_monoforum_chat|record_direct_message", ('nomorals/platform_gaps/remaining.py',)),
    _f("tg.edits", "telegram", "Message/media/caption edits",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:edit_message/edit_media/edit_caption/edit_progress",
       _LIVE, r"def edit_(message|media|caption)"),
    _f("tg.reactions", "telegram", "Reactions (incl. big reactions)",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:react (with_big path on bot route)", _LIVE,
       r"def react\b"),
    _f("tg.paid_reactions_stars", "telegram",
       "Paid (Stars) reactions & paid media",
       "Bot API paid media / Stars", "Telegram native; best bots",
       "partial", "nomorals/platform_gaps/telegram_more.py:send_paid_media/record_paid_reaction (paid_media/paid_reaction, owner policy gate)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; owner enables monetization + live Stars send/intake proof",
       r"send_paid_media|record_paid_reaction", ('nomorals/platform_gaps/telegram_more.py',)),
    _f("tg.stars_payments", "telegram",
       "Stars payments/subscriptions (vs fiat invoices)",
       "Bot API Stars (XTR)", _TG_BOT, "implemented",
       f"{T}:send_invoice/create_invoice_link subscription_period "
       "+ refund_star_payment/get_star_transactions/"
       "edit_user_star_subscription (Stars lifecycle)",
       "wave40 code-complete (fake transport); live-proof owed: "
       "owner enables monetization, subscription + refund live",
       r"\bXTR\b"),
    _f("tg.payments_fiat", "telegram",
       "Payments (invoices, pre-checkout, shipping)",
       "Bot API", _TG_BOT, "implemented",
       f"{T}:send_fiat_invoice/create_fiat_invoice_link "
       "provider_token + _handle_shipping_query/"
       "_handle_pre_checkout_query/parse_successful_payment "
       "(fiat lifecycle)",
       "wave40 code-complete (fake transport); live-proof owed: "
       "provider-token invoice + shipping round-trip live",
       r"def (send_invoice|create_invoice_link)"),
    _f("tg.gifts", "telegram", "Gifts (send/receive)",
       "MTProto/Bot API gift shape", "Telegram native", "partial",
       f"{T} gift token; {C} gift commands (Devon-side)",
       "name the native gift send/receive path or label Devon "
       "gifting as the equivalent",
       r"\bgift\b"),
    _f("tg.collectible_gifts", "telegram",
       "Collectible gifts (upgrade/auction/transfer)",
       "MTProto collectible shape", "Telegram native (newer)",
       "partial", "nomorals/platform_gaps/telegram_more.py:available_gifts/send_gift/parse_collectible_gift (collectible gift recognition, owner guard)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live gift send proof; upgrade/transfer MTProto probe + owner flow (refuses today)",
       r"parse_collectible_gift|send_gift", ('nomorals/platform_gaps/telegram_more.py',)),
    _f("tg.boosts", "telegram", "Channel boosts (read/convert updates)",
       "Bot API + MTProto", _TG_BOTH, "partial",
       f"{T}:admin_user_boosts/_convert_boost (read side)",
       "giving a boost as userbot + boost-gated perks named/live-"
       "proofed",
       r"def admin_user_boosts|def _convert_boost"),
    _f("tg.custom_emoji", "telegram", "Custom/premium emoji packs",
       "Bot API sticker/emoji sets", _TG_BOT, "implemented",
       f"{T}:create_or_extend_custom_emoji_pack/send_custom_emoji",
       _LIVE, r"def (create_or_extend_custom_emoji_pack|"
       r"send_custom_emoji)"),
    _f("tg.business_connection", "telegram",
       "Business connection / business chatbot",
       "Bot API business_connection", _TG_BOT, "partial",
       f"{T}:business_connections/_note_business_connection (intake)",
       "reply-as-business send path + rights scoping live-proofed",
       r"def business_connections|business_connection"),
    _f("tg.scheduled", "telegram", "Scheduled messages",
       "MTProto (userbot); Bot API cannot schedule", _TG_USER,
       "implemented",
       f"{T}:send_scheduled/send_scheduled_media (userbot route)",
       _LIVE + "; bot route stays platform-limited, labelled",
       r"def send_scheduled"),
    _f("tg.silent", "telegram", "Silent messages",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T} silent/disable_notification handling", _LIVE,
       r"silent|disable_notification"),
    _f("tg.spoiler", "telegram", "Spoiler media/text",
       "Bot API + MTProto entities", _TG_BOTH, "implemented",
       "nomorals/platform_gaps/top_partial.py:send_spoiler_text/send_spoiler_media/parse_spoiler_spans (UTF-16 spoiler entities + has_spoiler)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: spoiler entity + has_spoiler rendering",
       r"send_spoiler|spoiler_entities", ('nomorals/platform_gaps/top_partial.py',)),
    _f("tg.disappearing", "telegram", "Disappearing / auto-delete timer",
       "MTProto + Bot API", _TG_BOTH, "implemented",
       f"{T}:set_disappearing", _LIVE, r"def set_disappearing"),
    _f("tg.view_once_ttl", "telegram", "Self-destructing (TTL) media",
       "MTProto TTL media", _TG_USER, "partial",
       f"{T} view-once/TTL tokens in media handling",
       "name TTL send + receive semantics per route; never persist "
       "beyond the timer",
       r"view.?once|viewOnce"),
    _f("tg.pinned", "telegram", "Pinned messages (incl. unpin all)",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:admin_pin/admin_unpin/admin_unpin_all", _LIVE,
       r"def admin_pin"),
    _f("tg.voice_video_notes", "telegram", "Voice & video notes",
       "Bot API + MTProto media kinds", _TG_BOTH, "implemented",
       f"{T} voice_note/video_note media handling", _LIVE,
       r"voice_note|video_note"),
    _f("tg.voice_transcription", "telegram",
       "Voice transcription (Premium native vs Devon STT)",
       "native Premium; Devon STT", "Telegram Premium; best bots",
       "partial", f"{C}:/stt + /vnote (Devon-side)",
       "inline transcript on receipt; label Devon STT vs Premium",
       r"transcri", (C,)),
    _f("tg.translation", "telegram", "In-chat translation",
       "native Premium; Devon LLM", "Telegram Premium", "partial",
       f"{C} translate commands (Devon-side)",
       "one-tap translate affordance per surface; label Devon vs "
       "native",
       r"translat", (C,)),
    _f("tg.discussion_comments", "telegram",
       "Channel discussion group / comments",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:channel_discussion_link", _LIVE,
       r"def channel_discussion_link"),
    _f("tg.invite_links", "telegram",
       "Invite links (create/edit/revoke/referral)",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:admin_create_invite_link/admin_edit_invite_link/"
       "admin_revoke_invite_link/admin_referral_invite_link", _LIVE,
       r"def admin_(create|edit|revoke)_invite_link"),
    _f("tg.join_requests", "telegram", "Join requests / approval",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:admin_join_request/admin_answer_join_query/"
       "admin_dm_applicant", _LIVE, r"def admin_join_request"),
    _f("tg.slow_mode", "telegram", "Slow mode",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:admin_set_slow_mode/chat_slow_mode_delay", _LIVE,
       r"def admin_set_slow_mode"),
    _f("tg.admin_rights", "telegram",
       "Admin rights (promote/demote/restrict/ban sender chat)",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:admin_promote/admin_restrict/admin_ban_sender_chat/"
       "admin_my_rights", _LIVE,
       r"def admin_(promote|restrict|ban_sender_chat)"),
    _f("tg.member_tags", "telegram", "Member tags / custom titles",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:admin_set_member_tag", _LIVE, r"def admin_set_member_tag"),
    _f("tg.ephemeral_messages", "telegram",
       "Ephemeral messages (visible to one member)",
       "Bot API ephemeral send", _TG_BOT, "implemented",
       f"{T}:send_ephemeral (both adapter classes)", _LIVE,
       r"def send_ephemeral"),
    _f("tg.message_drafts", "telegram",
       "Message drafts / streaming replies",
       "Bot API sendMessageDraft", _TG_BOT, "implemented",
       f"{T}:send_message_draft", _LIVE, r"def send_message_draft"),
    _f("tg.rich_formatting", "telegram",
       "Rich formatting / entities / expandable quotes",
       "Bot API + MTProto entities", _TG_BOTH, "implemented",
       f"{T} entity/parse-mode handling throughout send path", _LIVE,
       r"parse_mode|entities"),
    _f('tg.link_preview_control', 'telegram', 'Link-preview control',
       'Bot API link_preview_options', 'Telegram native; Bot API', "partial",
       'nomorals/platform_gaps/telegram.py:LinkPreviewOptions/send_text (link_preview_options)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed into bot send path; live-proof rendering',
       r'link_preview|disable_web_page_preview', ('nomorals/platform_gaps/telegram.py',)),
    _f('tg.deep_links', 'telegram', 'Deep links / start parameters',
       'Bot API start/startapp params', 'Telegram native; Bot API', "partial",
       'nomorals/platform_gaps/telegram.py:build_deep_link/parse_deep_link/route_start (deep_link/start_param)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; route real /start payloads in adapter intake',
       r'deep_link|start_param|startapp', ('nomorals/platform_gaps/telegram.py',)),
    _f('tg.login_widget', 'telegram', 'Telegram Login widget',
       'web login widget + bot auth', 'Telegram platform', "partial",
       'nomorals/platform_gaps/telegram.py:verify_login_widget (login_widget HMAC, exact algorithm)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; mount on a Devon web surface',
       r'login_widget|telegram_login', ('nomorals/platform_gaps/telegram.py',)),
    _f("tg.passport", "telegram", "Telegram Passport",
       "Bot API passport data", _TG_BOT, "partial",
       "nomorals/platform_gaps/remaining.py:build_passport_request/record_passport_data (owner-gated off, fingerprint-only intake, decrypt refuses)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; owner-gated end-to-end + decrypt leg with key custody named; radar: Passport scope changes",
       r"build_passport_request|record_passport_data", ('nomorals/platform_gaps/remaining.py',)),
    _f("tg.games", "telegram", "Games platform (sendGame/scores)",
       "Bot API games", _TG_BOT,
       "partial", "nomorals/platform_gaps/telegram_more.py:send_game/set_game_score/game_high_scores (send_game/game_short_name)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; BotFather game registration + HTML5 hosting + live score proof",
       r"send_game|set_game_score", ('nomorals/platform_gaps/telegram_more.py',)),
    _f("tg.dice", "telegram", "Dice / animated emoji outcomes",
       "Bot API sendDice", _TG_BOT, "implemented",
       "nomorals/platform_gaps/top_partial.py:send_dice/parse_dice (sendDice + per-emoji value range read-back)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: sendDice live value read-back",
       r"send_dice|parse_dice", ('nomorals/platform_gaps/top_partial.py',)),
    _f("tg.location_contact", "telegram", "Location/venue/contact send",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:send_location/send_venue/send_contact", _LIVE,
       r"def send_(location|venue|contact)"),
    _f("tg.forward_copy", "telegram", "Forward / copy messages",
       "Bot API + MTProto", _TG_BOTH, "implemented",
       f"{T}:forward_post/copy_message", _LIVE,
       r"def (forward_post|copy_message)"),
    _f("tg.archive_mute_block", "telegram", "Archive/mute/block/report",
       "MTProto + Bot API", _TG_BOTH, "implemented",
       f"{T}:archive_chat/mute_chat/block_user/admin_report_peer",
       _LIVE, r"def (archive_chat|mute_chat|block_user)"),
    _f("tg.search_global", "telegram", "Global message search",
       "MTProto search", _TG_USER, "implemented",
       f"{T}:search_global/search_messages", _LIVE,
       r"def search_global"),
    _f("tg.profile", "telegram", "Profile/bio/photo (bot + user)",
       "Bot API bot fields; MTProto user profile", _TG_BOTH, "partial",
       f"{T}:set_bot_name/set_bot_description/user_photo_path "
       "(userbot own-profile set not named)",
       "name userbot own-profile set (name/bio/photo) or label "
       "bot-only",
       r"def set_bot_(name|description)"),
    _f("tg.privacy", "telegram", "Privacy settings",
       "MTProto privacy rules", _TG_USER, "partial",
       f"{T} privacy tokens throughout (read/write split unnamed)",
       "name privacy read vs write per category; live-proof",
       r"privacy"),
    _f("tg.two_step", "telegram", "Two-step verification management",
       "MTProto account password", _TG_USER, "partial",
       "nomorals/platform_gaps/unverified_partial.py:parse_two_step_status/two_step_guidance (hint masked, password refused unread, set owner-client-only)",
       "wave39 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; status read on userbot route; owner-guided enable proof",
       r"parse_two_step_status|two_step_guidance", ('nomorals/platform_gaps/unverified_partial.py',)),
    _f("tg.secret_chats", "telegram", "Secret chats",
       "MTProto secret-chat protocol (not Telethon route)",
       "Telegram native", "platform-limited",
       "none found (secret_chat absent in adapter)",
       "Telethon route does not carry secret chats; be-first route "
       "= dedicated secret-chat client leg if wanted",
       r"secret_chat"),
    _f("tg.mtproto_proxy", "telegram", "MTProto proxy links",
       "MTProto proxy protocol", "Telegram native",
       "partial", "nomorals/platform_gaps/telegram_more.py:build_proxy_link/parse_proxy_link/ProxyLink (mtproto_proxy/proxy_link)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; proxy serving leg if wanted; link surface is pure logic",
       r"build_proxy_link|parse_proxy_link", ('nomorals/platform_gaps/telegram_more.py',)),
    _f("tg.voice_chats", "telegram", "Voice chats / group calls",
       "MTProto group-call (WebRTC leg)", "Telegram native; best "
       "userbots", "partial",
       "nomorals/platform_gaps/remaining.py:parse_voice_chat_event/group_call_plan/bind_audio_room (recognition+plan, join refuses, native_voice_chat=False)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; group-call join/speak WebRTC leg proof; radar: MTProto group-call layer/native WebRTC options",
       r"parse_voice_chat_event|group_call_plan|bind_audio_room", ('nomorals/platform_gaps/remaining.py',)),
    _f("tg.live_streams", "telegram", "Channel/group livestreams (RTMP)",
       "MTProto live stream", "Telegram native", "partial",
       "nomorals/platform_gaps/unverified_partial.py:parse_live_stream/announce_live_stream (start mtproto_route_unbound, stream key refused unread)",
       "wave39 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; MTProto stream constructors + RTMP ingest probe",
       r"parse_live_stream|announce_live_stream", ('nomorals/platform_gaps/unverified_partial.py',)),
    _f("tg.giveaways", "telegram", "Giveaways (channel prize draws)",
       "Bot API/MTProto giveaway shape", "Telegram native", "partial",
       f"{T} giveaway token; {C} giveaway commands",
       "name native giveaway create/results intake vs Devon draws",
       r"giveaway"),
    _f("tg.affiliate", "telegram", "Affiliate programs (Stars referral)",
       "Bot API affiliate shape", "Telegram native (newer)",
       "partial", "nomorals/platform_gaps/telegram_more.py:register_affiliate/record_referral/record_stars_revenue (affiliate attribution ledger)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; native affiliate program enrollment/API probe; ledger precedes enabling",
       r"register_affiliate|record_stars_revenue", ('nomorals/platform_gaps/telegram_more.py',)),
    _f("tg.fact_check", "telegram", "Fact-check labels on posts",
       "MTProto fact-check shape", "Telegram native (newer)",
       "partial", "nomorals/platform_gaps/telegram_more.py:parse_fact_check/record_fact_check (fact_check recognition, apply refuses)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live channel-post label intake proof; never auto-apply",
       r"parse_fact_check|record_fact_check", ('nomorals/platform_gaps/telegram_more.py',)),
    _f("tg.ai_editor", "telegram", "AI editor / style rewrite in composer",
       "native composer AI; Devon LLM", "Telegram native (newer)",
       "partial", "nomorals/platform_gaps/telegram_more.py:rewrite/rewrite_prompt/REWRITE_STYLES (ai_editor Devon equivalent)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; bind LLM + composer surface; label vs native editor",
       r"def rewrite|REWRITE_STYLES", ('nomorals/platform_gaps/telegram_more.py',)),
    _f("tg.collectible_usernames", "telegram",
       "Collectible usernames / Fragment auctions",
       "MTProto + Fragment/TON", "Telegram native", "partial",
       f"{T} collectible tokens; {C} collectible commands",
       "read-only valuation/watch first; owner-asset guard before "
       "any bid/transfer",
       r"collectible"),
    _f("tg.bot_commands_menu", "telegram",
       "Bot command menu + per-scope commands",
       "Bot API setMyCommands scopes", _TG_BOT, "implemented",
       f"{T}:set_default_commands/admin_set_member_commands/"
       "admin_set_admin_commands", _LIVE,
       r"def (set_default_commands|admin_set_member_commands)"),
    _f("tg.webhook_polling", "telegram", "Webhook vs long-polling intake",
       "Bot API", _TG_BOT, "implemented",
       "nomorals/platform_gaps/top_partial.py:set_webhook/delete_webhook/webhook_info/intake_update (secret-token verify + drop-pending watermark beside polling)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: webhook delivery against a hosted endpoint",
       r"set_webhook|intake_update", ('nomorals/platform_gaps/top_partial.py',)),
    _f('tg.protected_content', 'telegram', 'Protected content (no-forward chats/posts)',
       'Bot API protect_content; MTProto noforwards', 'Telegram native; Bot API + MTProto userbot', "partial",
       'nomorals/platform_gaps/telegram.py:send_protected/may_forward (protect_content)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; respect inbound no-forward in memory/forward paths live',
       r'protect_content|protected_content|no_forward', ('nomorals/platform_gaps/telegram.py',)),
    _f('tg.message_effects', 'telegram', 'Message effects (full-screen)',
       'Bot API message_effect_id', 'Telegram native; Bot API', "partial",
       'nomorals/platform_gaps/telegram.py:register_effect/send_with_effect (message_effect_id)',
       'wave27 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; register real platform effect ids, live-proof',
       r'message_effect|effect_id', ('nomorals/platform_gaps/telegram.py',)),
    _f("tg.premium_gift", "telegram", "Premium subscription gifting",
       "MTProto/Bot API premium gift", "Telegram native", "partial",
       f"{T} premium-gift token; {C} gift commands",
       "name native premium-gift path; owner-spend guard",
       r"premium.{0,20}gift|gift.{0,20}premium"),
    _f("tg.newer_platform_bets", "telegram",
       "Passkeys / age verification / Cocoon AI compute",
       "native account/platform surfaces", "Telegram native (rolling)",
       "partial",
       "nomorals/platform_gaps/unverified_partial.py:NEWER_BETS/newer_bets_radar/record_bet_attestation (guidance+radar, enrolment owner-only)",
       "wave39 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; per-bet route probe; catalog split when verifiable",
       r"NEWER_BETS|newer_bets_radar", ('nomorals/platform_gaps/unverified_partial.py',)),
]

_ROWS += [
    # ----------------------------------------------------- Discord
    _f("dc.channels_dms", "discord", "Text channels & DMs (send/receive)",
       "user client (discord.py)", _DC_USER, "implemented",
       f"{D}:send/start_dm/history", _LIVE, r"def (send|start_dm)\b"),
    _f("dc.threads", "discord", "Threads (participate; create/archive)",
       "bot REST thread lifecycle; user client participate", _DC_BOT,
       "implemented",
       "nomorals/platform_gaps/top_partial.py:create_thread/create_thread_from_message/modify_thread/join_thread/list_active_threads (create/archive/lock/join/list)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: thread create/archive/lock in a live guild",
       r"create_thread|modify_thread", ('nomorals/platform_gaps/top_partial.py',)),
    _f('dc.forum_channels', 'discord', 'Forum channels',
       'gateway channel types', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:create_forum_channel/create_forum_post/modify_forum_channel/modify_post/list_archived_posts (forum_channel lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: provision bot account, live-proof forum post/tags',
       r'forum_channel|channel_type.{0,20}forum', ('nomorals/platform_gaps/discord_bot.py',)),
    _f('dc.media_channels', 'discord', 'Media channels',
       'gateway channel types', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:create_media_channel/create_media_post/modify_media_channel (media_channel lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: provision bot account, live-proof media channel',
       r'media_channel', ('nomorals/platform_gaps/discord_bot.py',)),
    _f('dc.slash_commands', 'discord', 'Slash / application commands',
       'bot account route scaffold (platform_gaps/discord_bot.py); user client cannot register', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:SlashCommand/register_command/sync_commands/list_commands/delete_command/handle_interaction/interaction_followup (slash lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: provision bot account + gateway leg, register live',
       r'slash|app_command|application_command', ('nomorals/platform_gaps/discord_bot.py',)),
    _f('dc.components', 'discord', 'Components (buttons/selects/modals)',
       'bot account only; Devon text buttons', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:button/select_menu/entity_select_menu/modal/send_message_with_components/parse_component_interaction/parse_modal_submit (components lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: provision bot account, live-proof component round-trip',
       r'button', ('nomorals/platform_gaps/discord_bot.py',)),
    _f("dc.embeds", "discord", "Rich embeds",
       "bot/webhook send; user receive", _DC_BOT, "implemented",
       "nomorals/platform_gaps/top_partial.py:Embed/send_embed/parse_embed (platform embed limits enforced + send/parse)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: embed send/render on the bot route",
       r"send_embed|parse_embed", ('nomorals/platform_gaps/top_partial.py',)),
    _f("dc.reactions", "discord", "Reactions (add/read)",
       "user client", _DC_USER, "implemented",
       f"{D}:react/read_reactions", _LIVE, r"def (react|read_reactions)"),
    _f("dc.super_reactions", "discord", "Super reactions",
       "native/Nitro surface", "Discord native",
       "partial", "nomorals/platform_gaps/discord_more.py:parse_super_reaction/record_super_reaction/send_super_reaction (super_reaction)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; gateway burst payload + bot send proof live",
       r"super_reaction", ('nomorals/platform_gaps/discord_more.py',)),
    _f("dc.polls", "discord", "Native polls (create/vote/results)",
       "gateway poll shape", _DC_BOT, "implemented",
       "nomorals/platform_gaps/top_partial.py:create_poll/expire_poll/poll_voters/parse_poll (create/expire/voters/results)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: poll create/vote/expire in a live guild",
       r"create_poll|expire_poll|parse_poll", ('nomorals/platform_gaps/top_partial.py',)),
    _f("dc.edits", "discord", "Message edits (own)",
       "user client", _DC_USER, "implemented",
       f"{D}:edit_message/edit_progress", _LIVE, r"def edit_message"),
    _f('dc.pinned', 'discord', 'Pinned messages',
       'user/bot pin endpoints', 'Discord native; user client', "implemented",
       'nomorals/platform_gaps/discord_bot.py:pin_message/unpin_message/list_pinned (pinned lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: live-proof with permission honesty',
       r'pin_message|pinned', ('nomorals/platform_gaps/discord_bot.py',)),
    _f("dc.voice_stage", "discord", "Voice channels & stage channels",
       "voice gateway (native leg)", _DC_BOT, "partial",
       "nomorals/platform_gaps/remaining.py:create_stage_instance/request_to_speak/voice_join_payload (stage REST + op4 plan, join refuses)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; bot stage/request-to-speak guild proof + voice gateway join/speak leg; radar: voice gateway/stage API changes",
       r"create_stage_instance|request_to_speak|voice_join_payload", ('nomorals/platform_gaps/remaining.py',)),
    _f("dc.soundboard", "discord", "Soundboard",
       "voice gateway soundboard", _DC_BOT,
       "partial", "nomorals/platform_gaps/discord_more.py:list_soundboard_sounds/create_soundboard_sound/send_soundboard_sound (soundboard)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; voice gateway leg for playback (send refuses without voice state) + bot proof",
       r"soundboard", ('nomorals/platform_gaps/discord_more.py',)),
    _f("dc.activities", "discord", "Embedded activities / apps launcher",
       "bot activities platform", _DC_BOT,
       "partial", "nomorals/platform_gaps/discord_more.py:launch_activity target_type=2 invite (embedded_activity launch)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; bot-account provisioning + activity launch proof in a live guild",
       r"launch_activity", ('nomorals/platform_gaps/discord_more.py',)),
    _f('dc.events', 'discord', 'Scheduled events',
       'guild scheduled-events API', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:create_scheduled_event/list_scheduled_events/modify_scheduled_event/delete_scheduled_event/list_event_users/parse_event_rsvp (scheduled_event lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: wire RSVP intake into calendar surface',
       r'scheduled_event|guild_event', ('nomorals/platform_gaps/discord_bot.py',)),
    _f('dc.automod', 'discord', 'AutoMod rules',
       'guild automod API (bot)', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:create_automod_rule/list_automod_rules/get_automod_rule/modify_automod_rule/delete_automod_rule (automod lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: provision bot account; Devon group-defense stays cross-platform equivalent',
       r'automod|auto_mod', ('nomorals/platform_gaps/discord_bot.py',)),
    _f('dc.audit_log', 'discord', 'Audit log reading',
       'guild audit-log API (bot)', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:fetch_audit_log/fetch_audit_log_page/summarize_audit_log (audit_log paging+summary)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: feed moderation ledger live',
       r'audit_log', ('nomorals/platform_gaps/discord_bot.py',)),
    _f('dc.roles_permissions', 'discord', 'Roles & permission overwrites (admin)',
       'guild admin API', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:create_role/list_roles/modify_role/delete_role/assign_role/remove_role/set_permission_overwrite/delete_permission_overwrite/member_roles (permission_overwrite lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: live-proof with permission honesty per route',
       r'def (create_role|assign_role|set_permissions)|permission_overwrite', ('nomorals/platform_gaps/discord_bot.py',)),
    _f("dc.onboarding_welcome", "discord",
       "Onboarding / welcome screen / server guide",
       "guild onboarding API (bot)", _DC_BOT,
       "partial", "nomorals/platform_gaps/discord_more.py:get/modify_onboarding + get/modify_welcome_screen (onboarding/welcome_screen)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; bot-account provisioning + onboarding proof in a live guild",
       r"modify_onboarding|modify_welcome_screen", ('nomorals/platform_gaps/discord_more.py',)),
    _f("dc.discovery", "discord", "Server discovery / directory",
       "discovery surfaces", "Discord native",
       "partial", "nomorals/platform_gaps/discord_more.py:get/modify_discovery_metadata/discovery_health (discovery listing health)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; bot-account provisioning + discovery metadata proof",
       r"discovery_metadata|discovery_health", ('nomorals/platform_gaps/discord_more.py',)),
    _f("dc.boosts_nitro", "discord", "Server boosts / Nitro perks",
       "native premium surfaces", "Discord native",
       "partial", "nomorals/platform_gaps/discord_more.py:parse_boost_state/boost_state/can_use_perk BOOST_PERKS (premium_tier/nitro gating)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live guild premium_tier read proof; Devon never grants boosts",
       r"parse_boost_state|BOOST_PERKS", ('nomorals/platform_gaps/discord_more.py',)),
    _f("dc.stickers_emoji", "discord", "Stickers & custom emoji (send)",
       "user/bot sticker send", _DC_USER, "partial",
       f"{D} sticker envelope recognition (receive only)",
       "sticker/emoji send + guild emoji/sticker inventory",
       r"sticker"),
    _f("dc.voice_messages", "discord", "Voice messages",
       "bot/user attachments (IS_VOICE_MESSAGE flag)", _DC_BOT,
       "implemented",
       "nomorals/platform_gaps/top_partial.py:send_voice_message/parse_voice_message (flag 8192 + waveform/duration attachment)",
       "wave35 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: voice-message send/playback on the bot route",
       r"send_voice_message|parse_voice_message", ('nomorals/platform_gaps/top_partial.py',)),
    _f("dc.voice_transcription", "discord", "Voice transcription",
       "Devon STT", "best Discord bots", "partial",
       f"{C}:/stt + /vnote (Devon-side)",
       "inline transcript on voice-message receipt",
       r"transcri", (C,)),
    _f("dc.forward", "discord", "Native message forwarding",
       "gateway forward shape", _DC_USER, "partial",
       f"{D} envelope carries a forward slot (always None today); "
       "no native forward send",
       "native forward send + forwarded-from recognition; "
       "copy-forward labelled until then",
       r'"forward"'),
    _f("dc.message_effects", "discord", "Message effects / emoji effects",
       "native effects surface", "Discord native (newer)", "partial",
       "nomorals/platform_gaps/remaining.py:parse_message_effect/send_effect_equivalent (recognition + reaction equivalent, native_message_effect=False)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live effect intake + native send shape probe; radar: effect send shape (experiment surfaces)",
       r"parse_message_effect|send_effect_equivalent", ('nomorals/platform_gaps/remaining.py',)),
    _f("dc.avatar_deco_shop", "discord",
       "Avatar decorations / profile effects / shop",
       "native collectibles shop", "Discord native",
       "partial", "nomorals/platform_gaps/discord_more.py:parse_profile_decorations/profile_decorations (avatar_decoration recognition)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live profile read proof; purchases owner-surface only (refuses)",
       r"avatar_decoration|parse_profile_decorations", ('nomorals/platform_gaps/discord_more.py',)),
    _f("dc.quests_orbs", "discord", "Quests / Orbs rewards",
       "native quests surface", "Discord native (newer)", "partial",
       "nomorals/platform_gaps/remaining.py:record_quest_payload/record_orbs_balance (owner-reported ledger, claim automation refuses)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; owner-reported intake shape proof; radar: Quests/Orbs surfaces/official API; claims owner-surface only",
       r"record_quest_payload|record_orbs_balance", ('nomorals/platform_gaps/remaining.py',)),
    _f("dc.family_center", "discord", "Family Center",
       "native safety surface", "Discord native", "partial",
       "nomorals/platform_gaps/remaining.py:family_center_guidance/record_family_center_attestation (guidance+attestation, teen access refuses)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; owner guidance walk on real guardian account; radar: Family Center surfaces/official API; no teen-account access",
       r"family_center_guidance|record_family_center_attestation", ('nomorals/platform_gaps/remaining.py',)),
    _f("dc.clips_remix", "discord", "Clips / remix media",
       "native media surfaces", "Discord native (newer)",
       "partial", "nomorals/platform_gaps/discord_more.py:parse_clip/clip_plan (clips/remix recognition + Devon clip pipeline)",
       "wave32 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live clip message intake + render leg execution",
       r"parse_clip|clip_plan", ('nomorals/platform_gaps/discord_more.py',)),
    _f('dc.webhooks', 'discord', 'Webhooks (create/send)',
       'channel webhooks API', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:create_webhook/list_webhooks/modify_webhook/send_webhook/edit_webhook_message/delete_webhook (webhook lifecycle; token redacted)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: secret handling via token reference live',
       r'webhook', ('nomorals/platform_gaps/discord_bot.py',)),
    _f('dc.autocomplete_context_menu', 'discord', 'Autocomplete & context-menu commands',
       'bot account route scaffold (platform_gaps/discord_bot.py); user client cannot register', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:register_autocomplete/handle_interaction + SlashCommand type user/message (autocomplete/context_menu lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: provision bot account, live-proof',
       r'autocomplete|context_menu', ('nomorals/platform_gaps/discord_bot.py',)),
    _f("dc.presence_status", "discord", "Presence / custom status",
       "user client presence", _DC_USER, "partial",
       f"{D}:typing + presence tokens; custom-status set unnamed",
       "custom status/activity set with owner control",
       r"typing"),
    _f("dc.history_search", "discord", "History & message search",
       "user client history; search API", _DC_USER, "partial",
       f"{D}:history (search not named)",
       "guild/DM search leg beside history paging",
       r"def history"),
    _f("dc.servers_members", "discord", "Servers/members/contacts listing",
       "user client", _DC_USER, "implemented",
       f"{D}:servers/members/contacts", _LIVE,
       r"def (servers|members|contacts)"),
    _f("dc.new_member_welcome", "discord", "New-member greeting hook",
       "user client member events", _DC_USER, "partial",
       f"{D} on_new_member hook (deduplicated across restarts)",
       "welcome flow parity with Telegram/WhatsApp group surfaces",
       r"on_new_member"),
    _f("dc.media_attachments", "discord", "Media/attachment send & fetch",
       "user client", _DC_USER, "implemented",
       f"{D}:send_media/fetch_media", _LIVE,
       r"def (send_media|fetch_media)"),
    _f("dc.quote_reply_mentions", "discord", "Replies & mentions",
       "user client", _DC_USER, "implemented",
       f"{D} quoted/mention handling in envelope + send path",
       _LIVE, r"mention"),
    _f("dc.markdown_spoiler_silent", "discord",
       "Markdown / spoiler / silent (@silent) messages",
       "user client message flags", _DC_USER, "partial",
       f"{D} markdown token; spoiler/silent absent",
       "spoiler wrapping + silent flag on send; formatting parity "
       "audit vs Telegram entities",
       r"markdown"),
    _f('dc.invites_slowmode_admin', 'discord', 'Invites / slowmode / channel admin',
       'guild admin API', 'Discord native; bot platform (gateway/API)', "implemented",
       'nomorals/platform_gaps/discord_bot.py:create_invite/list_invites/list_channel_invites/get_invite/revoke_invite/set_slowmode/modify_channel (invite/slowmode lifecycle)',
       'wave40 code-complete via social/chat/transport_seams pool (fake default, injected live legs); live-proof owed: live-proof with permission honesty',
       r'invite|slowmode|slow_mode', ('nomorals/platform_gaps/discord_bot.py',)),
    _f("dc.clyde_ai", "discord", "Clyde / native AI surfaces",
       "native AI", "Discord native", "partial",
       "nomorals/platform_gaps/remaining.py:parse_clyde_message/route_ai_mention/send_devon_reply (recognition + Devon-labelled routing, native_clyde=False)",
       "wave33 wired code-side via social/chat/transport_seams pool (fake default, injected live legs, still partial); live-proof owed; live Clyde intake recognition; radar: Clyde/native AI availability; never send as Clyde",
       r"parse_clyde_message|route_ai_mention", ('nomorals/platform_gaps/remaining.py',)),
]


# Wave-36/37 re-judge: the next-ten (wave 36) and deeper-ten
# (wave 37) partial rows now have departments wired code-side
# over the transport-seams pool (GAP_WIRING, registered wave 37)
# with bridge-verb translation for the new wa.* verbs.  Status
# stays partial for every row -- each names the leg code alone
# cannot close; evidence/probe now point at the department so
# verify_evidence re-greps the real implementation.
_REJUDGE: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    fid: (evidence, remedy, probe, (module,))
    for fid, evidence, remedy, probe, module in (
        ("wa.channel_stats",
         "nomorals/platform_gaps/next_partial.py:channel_stats/parse_channel_stats (honest counts, insights absent)",
         "wave36 wired + wave37 GAP_WIRING/bridge verbs (channel_info/channel_fetch); live-proof owed: counts on both bridges, native insights still absent",
         r"channel_stats|parse_channel_stats",
         "nomorals/platform_gaps/next_partial.py"),
        ("wa.block_report",
         "nomorals/platform_gaps/next_partial.py:block_contact/report_contact (separate acts, confirm gate)",
         "wave36 wired + wave37 bridge verbs (blocklist real, report_contact shape_unverified); live-proof owed: report shape both bridges",
         r"block_contact|report_contact",
         "nomorals/platform_gaps/next_partial.py"),
        ("tg.stars_payments",
         "nomorals/platform_gaps/next_partial.py:send_stars_subscription/refund_stars/star_transactions",
         "wave36 wired + wave37 GAP_WIRING; live-proof owed: real Stars subscription/cancel/refund",
         r"stars_subscription|refund_stars",
         "nomorals/platform_gaps/next_partial.py"),
        ("tg.payments_fiat",
         "nomorals/platform_gaps/next_partial.py:send_fiat_invoice/answer_pre_checkout (secret:// token only)",
         "wave36 wired + wave37 GAP_WIRING; live-proof owed: provider-token checkout + shipping/pre-checkout",
         r"send_fiat_invoice|answer_pre_checkout",
         "nomorals/platform_gaps/next_partial.py"),
        ("tg.business_connection",
         "nomorals/platform_gaps/next_partial.py:reply_as_business (rights-gated)",
         "wave36 wired + wave37 GAP_WIRING; live-proof owed: connected business can_reply send",
         r"reply_as_business|parse_business_connection",
         "nomorals/platform_gaps/next_partial.py"),
        ("tg.premium_gift",
         "nomorals/platform_gaps/next_partial.py:gift_premium (owner-spend guard + ledger)",
         "wave36 wired + wave37 GAP_WIRING; live-proof owed: owner-approved Premium gift",
         r"gift_premium|premium_gift",
         "nomorals/platform_gaps/next_partial.py"),
        ("dc.stickers_emoji",
         "nomorals/platform_gaps/next_partial.py:sticker send/inventory/custom_emoji_markup",
         "wave36 wired + wave37 GAP_WIRING; live-proof owed: sticker send in a live guild (bot provisioning owed)",
         r"custom_emoji_markup|parse_sticker_items",
         "nomorals/platform_gaps/next_partial.py"),
        ("dc.forward",
         "nomorals/platform_gaps/next_partial.py:native forward reference + parse_forward_snapshot; copy-forward labelled",
         "wave36 wired + wave37 GAP_WIRING; live-proof owed: native forward send + snapshot intake live",
         r"parse_forward_snapshot|copy_forward",
         "nomorals/platform_gaps/next_partial.py"),
        ("dc.presence_status",
         "nomorals/platform_gaps/next_partial.py:presence_payload (gateway op3, owner-gated)",
         "wave36 wired + wave37 GAP_WIRING; live-proof owed: gateway presence binding on bot route",
         r"presence_payload|parse_presence_update",
         "nomorals/platform_gaps/next_partial.py"),
        ("dc.history_search",
         "nomorals/platform_gaps/next_partial.py:guild search (indexing-aware) + history paging",
         "wave36 wired + wave37 GAP_WIRING; live-proof owed: guild search + paging in a live guild",
         r"parse_search_results|history_search|search_messages",
         "nomorals/platform_gaps/next_partial.py"),
        ("wa.sticker_maker",
         "nomorals/platform_gaps/deeper_partial.py:validate_sticker_pack/send_sticker_pack (native-law parity check)",
         "wave37 wired via transport_seams pool (fake default, still partial); live-proof owed: native-maker metadata + bridge pack send",
         r"validate_sticker_pack|send_sticker_pack",
         "nomorals/platform_gaps/deeper_partial.py"),
        ("wa.view_once_receive",
         "nomorals/platform_gaps/deeper_partial.py:open-once guard (never persist/re-forward, hash-only audit)",
         "wave37 wired code-side (still partial); live-proof owed: view-once receive both bridges + no-persist audit",
         r"note_view_once|open_view_once",
         "nomorals/platform_gaps/deeper_partial.py"),
        ("wa.broadcast_lists",
         "nomorals/platform_gaps/deeper_partial.py:broadcast_send labelled fan-out (receipts, opt-out, pacing)",
         "wave37 wired code-side (still partial, native_broadcast=False); live-proof owed: native broadcast-list probe both bridges",
         r"broadcast_send|broadcast_opt_out",
         "nomorals/platform_gaps/deeper_partial.py"),
        ("wa.voice_transcription",
         "nomorals/platform_gaps/deeper_partial.py:surface_transcript (Devon STT labelled, buttons)",
         "wave37 wired code-side (still partial); live-proof owed: inline transcript on a live voice note",
         r"surface_transcript",
         "nomorals/platform_gaps/deeper_partial.py"),
        ("tg.gifts",
         "nomorals/platform_gaps/deeper_partial.py:available_gifts/send_gift (spend guard) + parse_received_gift",
         "wave37 wired code-side (still partial); live-proof owed: owner-approved live gift send + intake",
         r"send_gift|parse_received_gift",
         "nomorals/platform_gaps/deeper_partial.py"),
        ("tg.boosts",
         "nomorals/platform_gaps/deeper_partial.py:user_boosts/parse_chat_boost/perk_gate",
         "wave37 wired code-side (still partial; giving is userbot-only); live-proof owed: boost update intake + give-boost probe",
         r"user_boosts|parse_chat_boost",
         "nomorals/platform_gaps/deeper_partial.py"),
        ("tg.view_once_ttl",
         "nomorals/platform_gaps/deeper_partial.py:send_ttl_media + TTL receive guard",
         "wave37 wired code-side (still partial); live-proof owed: TTL send/receive per route + no-persist audit",
         r"send_ttl_media|note_ttl_received",
         "nomorals/platform_gaps/deeper_partial.py"),
        ("tg.translation",
         "nomorals/platform_gaps/deeper_partial.py:translate_affordance/translate_text (Devon labelled, tokens protected)",
         "wave37 wired code-side (still partial); live-proof owed: one-tap translate on the live bot",
         r"translate_affordance|translate_text",
         "nomorals/platform_gaps/deeper_partial.py"),
        ("dc.voice_transcription",
         "nomorals/platform_gaps/deeper_partial.py:parse_voice_message + transcript surface with components",
         "wave37 wired code-side (still partial); live-proof owed: voice-message transcript in a live guild",
         r"parse_voice_message",
         "nomorals/platform_gaps/deeper_partial.py"),
        ("dc.new_member_welcome",
         "nomorals/platform_gaps/deeper_partial.py:welcome_member (generated copy, buttons, raid throttle)",
         "wave37 wired code-side (still partial); live-proof owed: join-triggered welcome + buttons live guild",
         r"welcome_member|welcome_copy",
         "nomorals/platform_gaps/deeper_partial.py"),
        # Wave-38 further-ten: last department-less partials.
        ("wa.list_messages",
         "nomorals/platform_gaps/further_partial.py:validate_list_message/send_list (ack learning, text fallback)",
         "wave38 wired code-side (still partial); live-proof owed: list rendering + tap return per bridge/account",
         r"validate_list_message|send_list",
         "nomorals/platform_gaps/further_partial.py"),
        ("wa.buttons",
         "nomorals/platform_gaps/further_partial.py:validate_buttons/send_buttons (quick-reply/CTA, ack learning)",
         "wave38 wired code-side (still partial); live-proof owed: quick-reply + CTA rendering per account",
         r"validate_buttons|send_buttons",
         "nomorals/platform_gaps/further_partial.py"),
        ("wa.reminders",
         "nomorals/platform_gaps/further_partial.py:set_reminder/due_reminders (Devon ledger, native=False)",
         "wave38 wired code-side (still partial); live-proof owed: native remind probe + Devon fire live",
         r"set_reminder|due_reminders",
         "nomorals/platform_gaps/further_partial.py"),
        ("wa.ai_summary_translate",
         "nomorals/platform_gaps/further_partial.py:summarise/translate (Devon AI labelled, tokens protected)",
         "wave38 wired code-side (still partial); live-proof owed: inline summary/translate on a live chat",
         r"def summarise|native_meta_ai",
         "nomorals/platform_gaps/further_partial.py"),
        ("tg.voice_transcription",
         "nomorals/platform_gaps/further_partial.py:surface_transcript (Devon STT labelled vs Premium)",
         "wave38 wired code-side (still partial); live-proof owed: inline transcript on receipt",
         r"surface_transcript|native_premium",
         "nomorals/platform_gaps/further_partial.py"),
        ("tg.profile",
         "nomorals/platform_gaps/further_partial.py:set_bot_profile + set_user_profile (userbot named unbound)",
         "wave38 wired code-side (still partial); live-proof owed: userbot own-profile set proof",
         r"set_bot_profile|set_user_profile",
         "nomorals/platform_gaps/further_partial.py"),
        ("tg.privacy",
         "nomorals/platform_gaps/further_partial.py:parse_privacy_rules/privacy_audit (read/write split named)",
         "wave38 wired code-side (still partial); live-proof owed: privacy read/write per category on userbot",
         r"parse_privacy_rules|privacy_audit",
         "nomorals/platform_gaps/further_partial.py"),
        ("tg.giveaways",
         "nomorals/platform_gaps/further_partial.py:parse_giveaway + open_draw/close_draw (Devon draw labelled)",
         "wave38 wired code-side (still partial); live-proof owed: native giveaway create/results intake",
         r"parse_giveaway|close_draw",
         "nomorals/platform_gaps/further_partial.py"),
        ("tg.collectible_usernames",
         "nomorals/platform_gaps/further_partial.py:parse_collectible/watch_collectible (read-only, bid refused)",
         "wave38 wired code-side (still partial); live-proof owed: valuation/watch live, bid owner-gated",
         r"parse_collectible|bid_collectible",
         "nomorals/platform_gaps/further_partial.py"),
        ("dc.markdown_spoiler_silent",
         "nomorals/platform_gaps/further_partial.py:compose_discord_markdown/send_formatted (spoiler + silent flag)",
         "wave38 wired code-side (still partial); live-proof owed: spoiler + silent send in a live guild",
         r"compose_discord_markdown|send_formatted",
         "nomorals/platform_gaps/further_partial.py"),
    )}
_ROWS = [
    replace(row, evidence=_REJUDGE[row.id][0],
            remedy=_REJUDGE[row.id][1], probe=_REJUDGE[row.id][2],
            probe_files=_REJUDGE[row.id][3])
    if row.id in _REJUDGE else row
    for row in _ROWS]

# Wave-41 promotions: bot-route lifecycles landed code-complete
# over fake transports (DiscordBotRoute + TelegramBotAdapter).
# Implemented means code-complete; every remedy names live proof
# still owed -- nothing here has run live.
_PROMOTED_W41: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    fid: (evidence,
          "wave41 code-complete (fake transport); live-proof owed: "
          + owed,
          probe, (module,))
    for fid, evidence, owed, probe, module in (
        ("dc.stickers_emoji",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute emoji/sticker CRUD + send_sticker_message/parse_custom_emoji",
         "emoji/sticker lifecycle + sticker send in a live guild (bot provisioning owed)",
         r"send_sticker_message|parse_custom_emoji",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.onboarding_welcome",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute get/modify_onboarding + get/modify_welcome_screen",
         "onboarding + welcome-screen proof in a live guild (bot provisioning owed)",
         r"modify_onboarding|modify_welcome_screen",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.discovery",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute get/modify_discovery_metadata/discovery_health",
         "discovery metadata read/write in a live guild (bot provisioning owed)",
         r"discovery_metadata|discovery_health",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.boosts_nitro",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute guild_boost_state/parse_boost_state/can_use_perk (grants_boosts=False)",
         "live guild premium_tier/boost read; Devon never grants boosts",
         r"guild_boost_state|BOOST_PERKS",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.history_search",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute channel_history/guild_search/parse_search_results",
         "history paging + guild search (incl. indexing state) in a live guild",
         r"channel_history|guild_search|parse_search_results",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.markdown_spoiler_silent",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute compose_markdown/send_formatted (SUPPRESS_NOTIFICATIONS)",
         "spoiler + silent send rendering in a live guild",
         r"compose_markdown|send_formatted|SUPPRESS_NOTIFICATIONS",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.forward",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute forward_message (message_reference type 1)/parse_forward_snapshot",
         "native forward send + snapshot intake in a live guild",
         r"forward_message|parse_forward_snapshot",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.presence_status",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute presence_payload (gateway op 3)/parse_presence_update",
         "gateway presence binding + status render on the bot route",
         r"presence_payload|parse_presence_update",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.new_member_welcome",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute parse_member_join/welcome_member (mention-scoped allowed_mentions)",
         "join-triggered welcome send in a live guild",
         r"parse_member_join|welcome_member",
         "nomorals/platform_gaps/discord_bot.py"),
        ("tg.checklists",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter send_checklist/edit_checklist (editMessageChecklist, business-connection gated)/parse_checklist",
         "checklist send/edit on a connected business account",
         r"send_checklist|editMessageChecklist|parse_checklist",
         "nomorals/social/chat/telegram.py"),
        ("tg.gifts",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter available_gifts/send_gift (owner-approved spend gate)/parse_received_gift",
         "owner-approved live gift send + received-gift intake",
         r"available_gifts|send_gift|parse_received_gift",
         "nomorals/social/chat/telegram.py"),
        ("tg.boosts",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter user_chat_boosts/boost_perk_gate (giving is userbot-only)",
         "boost read/update intake live; give-boost stays userbot route",
         r"user_chat_boosts|boost_perk_gate",
         "nomorals/social/chat/telegram.py"),
        ("tg.business_connection",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter get_business_connection/send_as_business/read_business_message/delete_business_messages (rights-gated)",
         "connected business account rights + can_reply send/read/delete live",
         r"get_business_connection|send_as_business",
         "nomorals/social/chat/telegram.py"),
        ("tg.paid_reactions_stars",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter send_paid_media (owner-approved Stars gate)/parse_paid_media/parse_paid_reaction",
         "owner-enabled monetization + live paid-media purchase/reaction intake",
         r"send_paid_media|parse_paid_reaction",
         "nomorals/social/chat/telegram.py"),
        ("tg.games",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter send_game/set_game_score/game_high_scores/parse_game_callback",
         "BotFather game registration + HTML5 hosting + live score round-trip",
         r"send_game|set_game_score|game_high_scores",
         "nomorals/social/chat/telegram.py"),
        ("tg.message_effects",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter send_with_effect (real effect id required)/parse_message_effect",
         "real platform effect-id send + intake render live",
         r"send_with_effect|parse_message_effect",
         "nomorals/social/chat/telegram.py"),
        ("tg.protected_content",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter send_protected/may_forward (protect_content honoured)",
         "protected send + no-forward honoured in forward/memory paths live",
         r"send_protected|may_forward",
         "nomorals/social/chat/telegram.py"),
        ("tg.link_preview_control",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter send_with_link_preview (conflict-validated options)",
         "link-preview disable/resize render proof on the live bot",
         r"send_with_link_preview",
         "nomorals/social/chat/telegram.py"),
        ("tg.deep_links",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter build_deep_link (username never guessed)/parse_deep_link/route_start_payload",
         "real /start payload intake + routing on the live bot",
         r"build_deep_link|parse_deep_link|route_start_payload",
         "nomorals/social/chat/telegram.py"),
    )}
_ROWS = [
    replace(row, status=ParityStatus.IMPLEMENTED,
            evidence=_PROMOTED_W41[row.id][0],
            remedy=_PROMOTED_W41[row.id][1],
            probe=_PROMOTED_W41[row.id][2],
            probe_files=_PROMOTED_W41[row.id][3])
    if row.id in _PROMOTED_W41 else row
    for row in _ROWS]

# Wave-42 promotions: sixteen partial rows whose real route
# lifecycle now exists code-side (DiscordBotRoute / TelegramBotAdapter
# / WhatsAppAdapter over fake transports, injected live legs).
# Live proof stays owed and is named in every remedy.
_PROMOTED_W42: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    fid: (evidence, remedy, probe, (module,))
    for fid, evidence, remedy, probe, module in (
        ("dc.super_reactions",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute send_super_reaction/remove_super_reaction (type=1)/parse_reaction_event",
         "wave42 code-complete; live-proof owed: burst reaction send/intake in a live guild (bot provisioning)",
         r"send_super_reaction|parse_reaction_event",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.soundboard",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute list/create/delete/send_soundboard_sound",
         "wave42 code-complete; live-proof owed: soundboard playback over voice gateway in a live guild",
         r"soundboard_sound",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.activities",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute launch_activity (invite target_type=2)",
         "wave42 code-complete; live-proof owed: activity launch tap in a live guild",
         r"launch_activity",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.voice_stage",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute stage instance CRUD/request_to_speak/voice_join_payload (op4)",
         "wave42 code-complete; live-proof owed: stage live + voice gateway join/speak leg",
         r"create_stage_instance|request_to_speak|voice_join_payload",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.avatar_deco_shop",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute get_user_profile_decorations/parse_avatar_decorations (purchases owner-only)",
         "wave42 code-complete read leg; live-proof owed: decoration/collectibles read on a real profile",
         r"parse_avatar_decorations|get_user_profile_decorations",
         "nomorals/platform_gaps/discord_bot.py"),
        ("dc.voice_transcription",
         "nomorals/platform_gaps/discord_bot.py:DiscordBotRoute parse_voice_message/transcribe_voice_message (injected STT, reply post)",
         "wave42 code-complete; live-proof owed: transcript reply on a live voice message",
         r"transcribe_voice_message|parse_voice_message",
         "nomorals/platform_gaps/discord_bot.py"),
        ("tg.suggested_posts",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter parse_suggested_post/approve_suggested_post/decline_suggested_post",
         "wave42 code-complete; live-proof owed: suggested-post approve/decline on a live channel",
         r"approve_suggested_post|decline_suggested_post|parse_suggested_post",
         "nomorals/social/chat/telegram.py"),
        ("tg.premium_gift",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter gift_premium_subscription (owner-approval + month/star validation)",
         "wave42 code-complete; live-proof owed: owner-approved Premium gift spend",
         r"gift_premium_subscription",
         "nomorals/social/chat/telegram.py"),
        ("tg.profile",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter get_bot_profile/set_bot_profile (caps validated; userbot leg named separate)",
         "wave42 code-complete bot leg; live-proof owed: profile set/read on live bot + userbot own-profile leg",
         r"get_bot_profile|set_bot_profile",
         "nomorals/social/chat/telegram.py"),
        ("tg.login_widget",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter verify_login_widget (exact HMAC + freshness)/login_widget_embed",
         "wave42 code-complete; live-proof owed: widget mounted on a Devon web surface, real login round-trip",
         r"verify_login_widget|login_widget_embed",
         "nomorals/social/chat/telegram.py"),
        ("tg.mtproto_proxy",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter build_proxy_link/parse_proxy_link (hex secret validated)",
         "wave42 code-complete link surface; live-proof owed: proxy serving leg if wanted, link tap-through",
         r"build_proxy_link|parse_proxy_link",
         "nomorals/social/chat/telegram.py"),
        ("tg.translation",
         "nomorals/social/chat/telegram.py:TelegramBotAdapter translate_message (injected translator, Devon-labelled, edit or reply)",
         "wave42 code-complete Devon leg; live-proof owed: translate on the live bot (native Premium never claimed)",
         r"translate_message",
         "nomorals/social/chat/telegram.py"),
        ("wa.poll_multiselect",
         "nomorals/social/chat/whatsapp.py:WhatsAppAdapter send_poll selectable_count/poll_results tally",
         "wave42 code-complete; live-proof owed: multi-select round-trip + tally on both bridges",
         r"selectable_count|poll_results",
         "nomorals/social/chat/whatsapp.py"),
        ("wa.voice_speed",
         "nomorals/social/chat/whatsapp.py:WhatsAppAdapter voice_speed_plan/send_voice_at_speed (atempo plan, injected runner)",
         "wave42 code-complete; live-proof owed: re-encode leg on a real voice note + sped send",
         r"voice_speed_plan|send_voice_at_speed",
         "nomorals/social/chat/whatsapp.py"),
        ("wa.hd_media",
         "nomorals/social/chat/whatsapp.py:WhatsAppAdapter send_media_hd (hd bridge flag, kind-gated)",
         "wave42 code-complete; live-proof owed: HD send per bridge, recipient-side resolution",
         r"send_media_hd",
         "nomorals/social/chat/whatsapp.py"),
        ("wa.sticker_reactions",
         "nomorals/social/chat/whatsapp.py:WhatsAppAdapter react_with_sticker/parse_sticker_reaction",
         "wave42 code-complete; live-proof owed: sticker reaction send + intake per bridge/account",
         r"react_with_sticker|parse_sticker_reaction",
         "nomorals/social/chat/whatsapp.py"),
    )}
_ROWS = [
    replace(row, status=ParityStatus.IMPLEMENTED,
            evidence=_PROMOTED_W42[row.id][0],
            remedy=_PROMOTED_W42[row.id][1],
            probe=_PROMOTED_W42[row.id][2],
            probe_files=_PROMOTED_W42[row.id][3])
    if row.id in _PROMOTED_W42 else row
    for row in _ROWS]


# Wave-43 promotions: sixteen partial rows whose adapter lifecycle
# now exists code-side (WhatsAppAdapter / TelegramBotAdapter over
# fake bridge verbs / fake Bot API, injected live legs). Live proof
# stays owed and is named in every remedy.
_PROMOTED_W43: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    fid: (evidence, remedy, probe, (module,))
    for fid, evidence, remedy, probe, module in (
        ('wa.list_messages',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter send_list_message (shape law, <=10 rows)/parse_interactive_tap',
         'wave43 code-complete; live-proof owed: list rendering + tap return per bridge/account',
         r"send_list_message|parse_interactive_tap",
         'nomorals/social/chat/whatsapp.py'),
        ('wa.buttons',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter send_buttons_message (quick-reply/CTA validation)/parse_interactive_tap',
         'wave43 code-complete; live-proof owed: quick-reply + CTA rendering per bridge/account',
         r"send_buttons_message",
         'nomorals/social/chat/whatsapp.py'),
        ('wa.business_quick_replies',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter upsert/list/delete/send_quick_reply (variable render, unfilled refuses)',
         'wave43 code-complete; live-proof owed: app-state quickReplies sync + send on a live business number',
         r"upsert_quick_reply|send_quick_reply",
         'nomorals/social/chat/whatsapp.py'),
        ('wa.business_away_greeting',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter set_business_automation/decide_auto_reply/handle_business_inbound',
         'wave43 code-complete; live-proof owed: inbound-triggered away/greeting on a live business number + app-state sync',
         r"set_business_automation|decide_auto_reply",
         'nomorals/social/chat/whatsapp.py'),
        ('wa.catalog_cart_orders',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter checkout_cart (minor-unit totals)/parse_order_message/update_order_status',
         'wave43 code-complete; live-proof owed: bridge order-message send/receive/status live',
         r"checkout_cart|parse_order_message|update_order_status",
         'nomorals/social/chat/whatsapp.py'),
        ('wa.flows',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter send_flow (Cloud payload, bridges refuse by name)/parse_flow_response',
         'wave43 code-complete; live-proof owed: Cloud provisioning + live flow round-trip',
         r"send_flow|parse_flow_response",
         'nomorals/social/chat/whatsapp.py'),
        ('wa.broadcast_lists',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter broadcast_send (labelled fan-out, opt-outs, receipts, native_broadcast=False)',
         'wave43 code-complete fan-out equivalent; live-proof owed: native broadcast-list probe on both bridges',
         r"broadcast_send",
         'nomorals/social/chat/whatsapp.py'),
        ('wa.live_location',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter start/update/stop_live_location (coord + duration law)',
         'wave43 code-complete; live-proof owed: liveLocationMessage render/update/stop on both bridges',
         r"start_live_location|update_live_location|stop_live_location",
         'nomorals/social/chat/whatsapp.py'),
        ('wa.group_events',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter create/rsvp/cancel_group_event/parse_event_rsvp',
         'wave43 code-complete; live-proof owed: eventMessage render + RSVP intake on both bridges',
         r"create_group_event|rsvp_group_event|parse_event_rsvp",
         'nomorals/social/chat/whatsapp.py'),
        ('wa.block_report',
         'nomorals/social/chat/whatsapp.py:WhatsAppAdapter block_user/report_contact (confirm-gated)/block_and_report (separate acts)',
         'wave43 code-complete; live-proof owed: report-contact shape proof on both bridges (block verb is real)',
         r"report_contact|block_and_report",
         'nomorals/social/chat/whatsapp.py'),
        ('tg.collectible_gifts',
         'nomorals/social/chat/telegram.py:TelegramBotAdapter available_gifts/send_gift (owner gate)/parse_collectible_gift/upgrade_or_transfer_gift (MTProto refusal named)',
         'wave43 code-complete; live-proof owed: live gift send + upgrade/transfer MTProto probe',
         r"parse_collectible_gift|upgrade_or_transfer_gift",
         'nomorals/social/chat/telegram.py'),
        ('tg.view_once_ttl',
         'nomorals/social/chat/telegram.py:TelegramBotAdapter send_ttl_media (injected userbot leg)/parse_ttl_media (no-persist guard)',
         'wave43 code-complete; live-proof owed: TTL send/receive per route + no-persist audit',
         r"send_ttl_media|parse_ttl_media",
         'nomorals/social/chat/telegram.py'),
        ('tg.voice_transcription',
         'nomorals/social/chat/telegram.py:TelegramBotAdapter transcribe_voice (injected STT, Devon-labelled, edit or reply)',
         'wave43 code-complete Devon leg; live-proof owed: inline transcript on receipt (native Premium never claimed)',
         r"transcribe_voice",
         'nomorals/social/chat/telegram.py'),
        ('tg.giveaways',
         'nomorals/social/chat/telegram.py:TelegramBotAdapter parse_giveaway_message/open/enter/close_giveaway_draw (seeded auditable Devon draw)',
         'wave43 code-complete; live-proof owed: native giveaway create/results intake + draw in a live chat',
         r"parse_giveaway_message|open_giveaway_draw|close_giveaway_draw",
         'nomorals/social/chat/telegram.py'),
        ('tg.affiliate',
         'nomorals/social/chat/telegram.py:TelegramBotAdapter register_affiliate/record_affiliate_referral/record_affiliate_revenue (attribution ledger)',
         'wave43 code-complete ledger; live-proof owed: native affiliate program enrollment/API probe',
         r"register_affiliate|record_affiliate_revenue",
         'nomorals/social/chat/telegram.py'),
        ('tg.ai_editor',
         'nomorals/social/chat/telegram.py:TelegramBotAdapter rewrite_message (style law, injected rewriter, Devon-labelled)',
         'wave43 code-complete Devon leg; live-proof owed: LLM binding + composer surface proof (native editor never claimed)',
         r"rewrite_message|REWRITE_STYLES",
         'nomorals/social/chat/telegram.py'),
    )}
_ROWS = [
    replace(row, status=ParityStatus.IMPLEMENTED,
            evidence=_PROMOTED_W43[row.id][0],
            remedy=_PROMOTED_W43[row.id][1],
            probe=_PROMOTED_W43[row.id][2],
            probe_files=_PROMOTED_W43[row.id][3])
    if row.id in _PROMOTED_W43 else row
    for row in _ROWS]

# Wave-44 promotions: twelve partial rows whose missing leg now
# exists code-side (nomorals/platform_gaps/wave44_partial.py over
# fake transports, injected render/STT/LLM/userbot/media/RTMP/
# Fragment legs).  Live proof stays owed, named in every remedy.
# Guidance/recognition/owner-client rows stay partial by name.
_PROMOTED_W44: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    fid: (evidence, remedy, probe, (module,))
    for fid, evidence, remedy, probe, module in (
        ('wa.status_music_collage',
         'nomorals/platform_gaps/wave44_partial.py:render_and_send_collage_status (plan -> injected render leg -> status_send)/parse_status_music',
         'wave44 code-complete Devon-composed equivalent; live-proof owed: render leg + bridge status_send acceptance, native music picker never claimed',
         r"render_and_send_collage_status|parse_status_music",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('wa.sticker_maker',
         'nomorals/platform_gaps/wave44_partial.py:make_and_send_sticker_pack (render 512 webp -> validate -> send)/parse_sticker_pack_message',
         'wave44 code-complete; live-proof owed: bridge pack send + recipient-side pack metadata acceptance',
         r"make_and_send_sticker_pack|parse_sticker_pack_message",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('wa.view_once_receive',
         'nomorals/platform_gaps/wave44_partial.py:receive_view_once/open_view_once (intake parse, media never carried, open-once guard)',
         'wave44 code-complete receive leg; live-proof owed: view-once receive on both bridges + no-persist audit live',
         r"receive_view_once|parse_view_once_message",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('wa.click_to_whatsapp_ads',
         'nomorals/platform_gaps/wave44_partial.py:record_ctwa_conversion/ctwa_funnel_report (first-touch attribution + deduped conversions)',
         'wave44 code-complete intake/attribution; live-proof owed: live CTWA first-message referral + conversion round-trip; ads side stays Meta',
         r"record_ctwa_conversion|ctwa_funnel_report",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('wa.voice_transcription',
         'nomorals/platform_gaps/wave44_partial.py:transcribe_voice_note (injected STT, deduped, Devon-labelled surface)',
         'wave44 code-complete Devon leg; live-proof owed: inline transcript on a live voice note (native transcription never claimed)',
         r"transcribe_voice_note",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('wa.reminders',
         'nomorals/platform_gaps/wave44_partial.py:reminder_report (set/snooze/cancel/due + exactly-once fire, labelled)',
         'wave44 code-complete Devon ledger equivalent; live-proof owed: reminder fire in a live chat, native remind probe',
         r"reminder_report",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('wa.ai_summary_translate',
         'nomorals/platform_gaps/wave44_partial.py:summarise_chunked/translate_and_send (injected LLM legs, token-protected, labelled)',
         'wave44 code-complete Devon leg; live-proof owed: summary/translate on a live chat (Meta AI never claimed)',
         r"summarise_chunked|translate_and_send",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('tg.privacy',
         'nomorals/platform_gaps/wave44_partial.py:fetch_privacy/set_privacy_verified (injected userbot leg, verify-after-write)',
         'wave44 code-complete; live-proof owed: privacy read/write per category on the userbot route',
         r"fetch_privacy|set_privacy_verified",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('tg.voice_chats',
         'nomorals/platform_gaps/wave44_partial.py:join_voice_chat/set_voice_chat_mute/leave_voice_chat (injected media leg, unbound refuses)',
         'wave44 code-complete; live-proof owed: group-call join/speak/leave with the real media leg',
         r"join_voice_chat|leave_voice_chat",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('tg.live_streams',
         'nomorals/platform_gaps/wave44_partial.py:start_live_stream_bound/stop_live_stream (injected MTProto/RTMP leg, stream keys refused unread)',
         'wave44 code-complete; live-proof owed: MTProto stream start/stop + RTMP ingest with the real leg',
         r"start_live_stream_bound|stop_live_stream",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('tg.collectible_usernames',
         'nomorals/platform_gaps/wave44_partial.py:record_valuation/bid_collectible_bound (history, crossing alerts, owner-gated Fragment leg)',
         'wave44 code-complete; live-proof owed: valuation feed + owner-approved bid with the real Fragment route',
         r"record_valuation|bid_collectible_bound",
         'nomorals/platform_gaps/wave44_partial.py'),
        ('dc.clips_remix',
         'nomorals/platform_gaps/wave44_partial.py:render_and_send_clip/record_clip (injected render leg, remix plan, native intake)',
         'wave44 code-complete Devon pipeline equivalent; live-proof owed: render leg + clip send/intake in a live guild',
         r"render_and_send_clip|record_clip",
         'nomorals/platform_gaps/wave44_partial.py'),
    )}
_ROWS = [
    replace(row, status=ParityStatus.IMPLEMENTED,
            evidence=_PROMOTED_W44[row.id][0],
            remedy=_PROMOTED_W44[row.id][1],
            probe=_PROMOTED_W44[row.id][2],
            probe_files=_PROMOTED_W44[row.id][3])
    if row.id in _PROMOTED_W44 else row
    for row in _ROWS]

# Wave-45 promotions: ten of the eighteen remaining partials
# whose missing leg was code Devon can supply honestly
# (nomorals/platform_gaps/wave45_partial.py over fake transports:
# render/payment-verifier/insights/username/live-story/effect/LLM
# injected legs, snapshot + evidence-replay + intake dedupe
# ledgers, owner-reviewed Devon labels).  Live proof stays owed,
# named in every remedy.  The eight owner-client/account-surface
# rows (wa.chat_lock, wa.passkeys, wa.encrypted_backup,
# tg.passport, tg.two_step, tg.newer_platform_bets,
# dc.quests_orbs, dc.family_center) stay partial by name.
_PROMOTED_W45: dict[str, tuple[str, str, str, tuple[str, ...]]] = {
    fid: (evidence, remedy, probe, (module,))
    for fid, evidence, remedy, probe, module in (
        ('wa.sticker_annotations',
         'nomorals/platform_gaps/wave45_partial.py:render_and_send_annotated (plan -> injected render leg -> annotated send, native_annotation=False)',
         'wave45 code-complete Devon-rendered equivalent; live-proof owed: render leg + live annotated send on both bridges, native annotation metadata never claimed',
         r"render_and_send_annotated",
         'nomorals/platform_gaps/wave45_partial.py'),
        ('wa.channel_stats',
         'nomorals/platform_gaps/wave45_partial.py:channel_stats_report/parse_channel_insights (bridge counts + snapshot trend + injected insights leg, absent fields named)',
         'wave45 code-complete; live-proof owed: counts on both bridges + native insights leg against a real channel admin surface',
         r"channel_stats_report|parse_channel_insights",
         'nomorals/platform_gaps/wave45_partial.py'),
        ('wa.channel_monetization',
         'nomorals/platform_gaps/wave45_partial.py:intake_payment_evidence (verified evidence intake, replay dedupe -> grant/entitlement/revoke, native_subscription=False)',
         'wave45 code-complete Devon gating; live-proof owed: payment verifier against a real provider receipt + entitlement in a live channel, native subscription route watch',
         r"intake_payment_evidence",
         'nomorals/platform_gaps/wave45_partial.py'),
        ('wa.usernames',
         'nomorals/platform_gaps/wave45_partial.py:check_username/claim_username_bound/resolve_username (injected leg, owner-confirmed, verify-after-claim, LID-only mapping)',
         'wave45 code-complete; live-proof owed: availability/claim on the real rollout route + LID-only round-trip, phone never reverse-mapped',
         r"claim_username_bound|check_username",
         'nomorals/platform_gaps/wave45_partial.py'),
        ('wa.avatar',
         'nomorals/platform_gaps/wave45_partial.py:render_persona_stickers/send_avatar_sticker/record_avatar_message (render leg -> persona card -> send, intake dedupe, native_avatar=False)',
         'wave45 code-complete Devon persona equivalent; live-proof owed: persona sticker send on both bridges + live avatar/Meta-AI intake shape, Meta avatar never claimed',
         r"render_persona_stickers",
         'nomorals/platform_gaps/wave45_partial.py'),
        ('tg.live_stories',
         'nomorals/platform_gaps/wave45_partial.py:start_live_story_bound/stop_live_story/record_live_story (injected MTProto live-story leg, announce, intake dedupe)',
         'wave45 code-complete; live-proof owed: MTProto live-story start/stop + intake shape with the real leg, Devon session stays the labelled fallback',
         r"start_live_story_bound|stop_live_story",
         'nomorals/platform_gaps/wave45_partial.py'),
        ('tg.direct_messages_channel',
         'nomorals/platform_gaps/wave45_partial.py:ingest_direct_message/reply_direct_message/direct_message_report (monoforum intake dedupe -> triage -> routed reply)',
         'wave45 code-complete; live-proof owed: live monoforum intake + reply routing on a real direct-messages channel',
         r"ingest_direct_message|parse_monoforum_update",
         'nomorals/platform_gaps/wave45_partial.py'),
        ('tg.fact_check',
         'nomorals/platform_gaps/wave45_partial.py:record_fact_check/propose_devon_label/approve_and_send_label (native intake + owner-reviewed Devon label, native apply refuses)',
         'wave45 code-complete Devon label lifecycle; live-proof owed: live channel-post native label intake + reviewed Devon label in a live chat, never auto-applied',
         r"propose_devon_label|approve_and_send_label",
         'nomorals/platform_gaps/wave45_partial.py'),
        ('dc.message_effects',
         'nomorals/platform_gaps/wave45_partial.py:send_message_effect/record_message_effect (injected native-effect leg echo-verified, labelled reaction fallback, intake dedupe)',
         'wave45 code-complete; live-proof owed: native effect send + intake in a live guild with the real leg',
         r"send_message_effect",
         'nomorals/platform_gaps/wave45_partial.py'),
        ('dc.clyde_ai',
         'nomorals/platform_gaps/wave45_partial.py:answer_ai_mention/record_clyde_message (mention -> injected LLM -> Devon-labelled reply, deduped, never as Clyde)',
         'wave45 code-complete Devon AI surface; live-proof owed: live Clyde intake recognition + Devon reply in a live guild, native Clyde never claimed',
         r"answer_ai_mention",
         'nomorals/platform_gaps/wave45_partial.py'),
    )}
_ROWS = [
    replace(row, status=ParityStatus.IMPLEMENTED,
            evidence=_PROMOTED_W45[row.id][0],
            remedy=_PROMOTED_W45[row.id][1],
            probe=_PROMOTED_W45[row.id][2],
            probe_files=_PROMOTED_W45[row.id][3])
    if row.id in _PROMOTED_W45 else row
    for row in _ROWS]


# Parked future routes (wave 44): radar notes only.  A parked
# route is NOT a catalog row, NOT a build commitment, and no
# current work may depend on it.  Stephanie parked Telegram
# Serverless 2026-12-24: note it as a possible future route,
# build nothing on it, and earn speed without it (lanes/queues
# on the routes Devon already runs).  Unparking is her call.
PARKED_ROUTES: tuple[dict[str, Any], ...] = (
    {
        "id": "tg.serverless",
        "platform": "telegram",
        "name": "Telegram Serverless",
        "status": "parked",
        "parked_by": "Stephanie",
        "parked_at": "2026-12-24",
        "build": False,
        "catalog_row": False,
        "note": "Future route only. No build, no dependency: "
                "Devon's speed work proceeds on the Bot API / "
                "MTProto userbot routes already running and "
                "must not wait on, or assume, a serverless "
                "route. Radar re-checks the surface; unparking "
                "is Stephanie's explicit call.",
        "radar": "Telegram serverless/bot-hosting surface: "
                 "route shape, limits, and whether it beats "
                 "the current lanes on latency/ordering",
    },
)


def parked_routes() -> tuple[dict[str, Any], ...]:
    """Parked future routes: radar notes, never catalog rows."""
    return PARKED_ROUTES


CATALOG: tuple[Feature, ...] = tuple(_ROWS)


# ------------------------------------------------------------ queries

def catalog(platform: Optional[str] = None,
            status: Optional[str | ParityStatus] = None
            ) -> tuple[Feature, ...]:
    """Catalog rows, optionally filtered by platform and/or status."""
    rows = CATALOG
    if platform:
        rows = tuple(r for r in rows if r.platform == platform)
    if status:
        want = ParityStatus(status)
        rows = tuple(r for r in rows if r.status is want)
    return rows


def catalog_dict(platform: Optional[str] = None,
                 status: Optional[str | ParityStatus] = None
                 ) -> dict[str, Any]:
    """Machine-readable catalog: counts + feature rows."""
    rows = catalog(platform, status)
    return {"counts": counts(rows),
            "features": [r.to_dict() for r in rows]}


def counts(rows: Iterable[Feature] = CATALOG) -> dict[str, Any]:
    """Feature counts by status, overall and per platform."""
    rows = tuple(rows)
    by_status = Counter(r.status.value for r in rows)
    by_platform: dict[str, dict[str, int]] = {}
    for r in rows:
        by_platform.setdefault(r.platform, Counter())[r.status.value] += 1
    return {
        "total": len(rows),
        "by_status": {s.value: by_status.get(s.value, 0)
                      for s in ParityStatus},
        "by_platform": {p: {s.value: c.get(s.value, 0)
                            for s in ParityStatus}
                        for p, c in sorted(by_platform.items())},
    }


def gap_report(rows: Iterable[Feature] = CATALOG) -> dict[str, Any]:
    """Everything not implemented, priority-ordered, with remedies."""
    rows = tuple(rows)
    open_rows = sorted(
        (r for r in rows if r.status is not ParityStatus.IMPLEMENTED),
        key=lambda r: (-r.priority, r.platform, r.id))
    return {"counts": counts(rows),
            "open": [r.to_dict() for r in open_rows]}


def render_markdown(report: Optional[dict[str, Any]] = None) -> str:
    """Human-readable gap report (markdown)."""
    report = report if report is not None else gap_report()
    c = report["counts"]
    lines = ["# Platform feature-parity gap report", "",
             f"Catalog: {c['total']} features — "
             + ", ".join(f"{k} {v}" for k, v in c["by_status"].items()
                         if v),
             "", "| Platform | " +
             " | ".join(s.value for s in ParityStatus) + " |",
             "|---|" + "---|" * len(ParityStatus)]
    for platform, per in c["by_platform"].items():
        lines.append(f"| {platform} | " + " | ".join(
            str(per[s.value]) for s in ParityStatus) + " |")
    lines += ["", "## Open items (priority order)", ""]
    for row in report["open"]:
        lines.append(
            f"- **[{row['status']}] {row['platform']} — "
            f"{row['feature']}** (`{row['id']}`)\n"
            f"  - routes: {row['routes']}; benchmark: "
            f"{row['benchmark']}\n"
            f"  - evidence: {row['evidence']}\n"
            f"  - remedy: {row['remedy']}")
    lines.append("")
    lines.append("Evidence is grep-based (adapter code presence), "
                 "not live proof; `unverified` rows need a live/"
                 "route probe before any verdict change.")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------- radar signals

def signals_for_gaps(rows: Iterable[Feature] = CATALOG, *,
                     now: Optional[float] = None,
                     statuses: Sequence[ParityStatus] = (
                         ParityStatus.GAP, ParityStatus.PARTIAL,
                         ParityStatus.UNVERIFIED),
                     limit: Optional[int] = None) -> list[Signal]:
    """Radar signals for open parity items, in the producer shape
    (``producers._signal``: raw producer/provenance pairs, source
    ``producer:<name>``, kind PLATFORM, stable external_id so the
    ledger dedupes across runs)."""
    now = time.time() if now is None else now
    wanted = set(statuses)
    open_rows = sorted(
        (r for r in rows if r.status in wanted),
        key=lambda r: (-r.priority, r.platform, r.id))
    if limit is not None:
        open_rows = open_rows[:max(0, limit)]
    signals = []
    for r in open_rows:
        signals.append(Signal(
            name=f"platform parity {r.status.value}: {r.platform} "
                 f"{r.feature}",
            kind=SignalKind.PLATFORM,
            source="producer:platform_parity_audit",
            external_id=f"parity-audit:{r.id}",
            summary=(f"{r.platform} feature '{r.feature}' is "
                     f"{r.status.value} in Devon (routes: {r.routes}; "
                     f"benchmark: {r.benchmark}). Evidence: "
                     f"{r.evidence}. Remedy: {r.remedy}"),
            capabilities=(r.id, r.feature),
            departments=("community", "tech_radar"),
            evidence=(r.evidence,),
            maturity=Maturity.BETA,
            trust=0.7,   # grep evidence, not live proof
            cost={3: 0.6, 2: 0.4, 1: 0.8, 0: 0.0}[r.priority],
            discovered_at=now,
            raw=(("producer", "platform_parity_audit"),
                 ("provenance", "local"),
                 ("parity_status", r.status.value),
                 ("platform", r.platform)),
        ))
    return signals


class PlatformParityProducer:
    """Producer-shaped adapter (duck-typed ``ProducerContext``):
    ``produce(ctx)`` emits gap signals, capped by ``ctx.cap`` when
    present, clocked by ``ctx.clock`` when present.  Registration in
    ``producers.default_producers`` is a separate, deliberate step —
    this organ never auto-registers."""

    name = "platform_parity_audit"
    provenance = "local"

    def __init__(self, rows: Iterable[Feature] = CATALOG) -> None:
        self._rows = tuple(rows)
        self.last_scan: dict[str, Any] = {}

    def produce(self, ctx: Any = None) -> list[Signal]:
        clock = getattr(ctx, "clock", None)
        now = clock() if callable(clock) else time.time()
        signals = signals_for_gaps(self._rows, now=now)
        cap = getattr(ctx, "cap", None)
        if callable(cap):
            signals = cap(signals)
        self.last_scan = {"counts": counts(self._rows),
                          "signals": len(signals), "at": now}
        return signals


# --------------------------------------------------- evidence re-check

@dataclass(frozen=True)
class Drift:
    feature_id: str
    kind: str        # evidence_missing | gap_probe_present
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def verify_evidence(root: str | Path,
                    rows: Iterable[Feature] = CATALOG) -> list[Drift]:
    """Re-grep every row's probe under ``root``.

    Drift = an implemented/partial row whose probe no longer matches
    (evidence rotted or code moved), or a gap row whose probe now
    matches (someone may have built it — re-judge, don't auto-
    upgrade).  Platform-limited/unverified rows are manual-check by
    definition and never drift-flagged either way."""
    root = Path(root)
    cache: dict[str, str] = {}

    def text(rel: str) -> str:
        if rel not in cache:
            try:
                cache[rel] = (root / rel).read_text(
                    encoding="utf-8", errors="ignore")
            except OSError:
                cache[rel] = ""
        return cache[rel]

    drift: list[Drift] = []
    for r in rows:
        found = any(re.search(r.probe, text(f), re.IGNORECASE)
                    for f in r.files())
        if r.status in (ParityStatus.IMPLEMENTED, ParityStatus.PARTIAL) \
                and not found:
            drift.append(Drift(
                r.id, "evidence_missing",
                f"probe /{r.probe}/ not found in {list(r.files())}; "
                f"claimed evidence: {r.evidence}"))
        elif r.status is ParityStatus.GAP and found:
            drift.append(Drift(
                r.id, "gap_probe_present",
                f"probe /{r.probe}/ now matches in "
                f"{list(r.files())}; re-judge gap verdict"))
    return drift


@dataclass(frozen=True)
class ParityAudit:
    counts: dict[str, Any]
    open_items: tuple[dict[str, Any], ...]
    drift: tuple[Drift, ...]
    signals: tuple[Signal, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"counts": self.counts,
                "open": list(self.open_items),
                "drift": [d.to_dict() for d in self.drift],
                "signals": [s.id for s in self.signals]}


def audit(root: Optional[str | Path] = None, *,
          now: Optional[float] = None,
          rows: Iterable[Feature] = CATALOG) -> ParityAudit:
    """Full audit: counts + open items + (optional) evidence drift
    against ``root`` + gap signals."""
    rows = tuple(rows)
    report = gap_report(rows)
    drift = tuple(verify_evidence(root, rows)) if root else ()
    return ParityAudit(counts=report["counts"],
                       open_items=tuple(report["open"]),
                       drift=drift,
                       signals=tuple(signals_for_gaps(rows, now=now)))


# ----------------------------------------------------------------- CLI

def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="platform_parity",
        description="Devon vs WhatsApp/Telegram/Discord native "
                    "feature-parity audit")
    parser.add_argument("--platform",
                        choices=["whatsapp", "telegram", "discord"])
    parser.add_argument("--status",
                        choices=[s.value for s in ParityStatus])
    parser.add_argument("--json", action="store_true",
                        help="machine-readable catalog/gap JSON")
    parser.add_argument("--gaps", action="store_true",
                        help="only open (non-implemented) items")
    parser.add_argument("--verify-root", metavar="PATH",
                        help="re-grep evidence probes under PATH and "
                             "report drift")
    parser.add_argument("--signals", action="store_true",
                        help="emit radar signal ids for open items")
    args = parser.parse_args(argv)

    rows = catalog(args.platform, args.status)
    if args.verify_root:
        drift = verify_evidence(args.verify_root, rows)
        if args.json:
            print(json.dumps({"drift": [d.to_dict() for d in drift]},
                             indent=2))
        elif drift:
            for d in drift:
                print(f"DRIFT {d.kind} {d.feature_id}: {d.detail}")
        else:
            print(f"no evidence drift across {len(rows)} features")
        return 1 if drift else 0
    if args.signals:
        for sig in signals_for_gaps(rows):
            print(f"{sig.id}  {sig.name}")
        return 0
    if args.json:
        payload = gap_report(rows) if args.gaps else catalog_dict(
            args.platform, args.status)
        print(json.dumps(payload, indent=2))
        return 0
    print(render_markdown(gap_report(rows)), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
