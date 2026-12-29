"""WhatsApp route capability layer: which route can do which WA verb.

Wave 25. Devon is not bound to one WhatsApp connection route
(Stephanie, wave 18): the Node/Baileys bridge, the Go/whatsmeow
bridge, the official Cloud API, and the official client surface each
have different powers. :mod:`.route_router` already picks a best
route for coarse capabilities (``text``/``buttons``/``edit``…); this
module is the fine-grained WhatsApp feature layer underneath it —
sticker save/download, sticker-as-reaction annotation
(``associationType`` 11), channel annotation, reactions, edits,
polls, view-once, lists/buttons, status, communities, Business
catalog/labels, broadcast, disappearing messages, pinned/starred,
voice-note speed/transcription.

Laws:

* **Honest cells.** Every (feature x route) cell is one of
  ``supported`` / ``partial`` / ``unsupported`` / ``unverified`` and
  carries an evidence note. ``unverified`` means the protocol shape
  is believed to exist but no live proof has been run in this repo —
  it is never silently promoted to ``supported``, and the picker
  will not choose an unverified cell unless the caller explicitly
  opts in (``allow_unverified=True``). No guessed URLs: evidence is
  prose naming the mechanism (Baileys function, whatsmeow proto,
  Cloud API message type, adapter code in this repo).
* **Capability-best, then preference.** The picker ranks by support
  grade first (a ``supported`` route beats a ``partial`` one even if
  the partial route is preferred), then owner preference, health,
  cost, latency. The official client is a capability reference, not
  a programmable route: it is excluded from picks unless explicitly
  requested, so "the app can do it" never masquerades as "Devon
  can do it".
* **Failover only on actual failure.** :func:`execute` mirrors
  :class:`.route_router.RouteRouter.send` semantics over the ranked
  WA routes: success is final, a definitive refusal is final, an
  ambiguous (delivery-unknown) failure parks the dedupe key
  uncertain and stops the chain, and only a retryable failure moves
  to the next route. Exactly-once rides the same dedupe-ledger seam
  (:class:`.route_router.InMemoryDedupeLedger` by default).
* **Pure payload specs.** The Baileys builders emit plain dicts —
  ``generateWAMessageContent``-equivalent content specs and
  ``relayMessage`` envelope specs — for a bridge/fake transport to
  execute. Nothing here opens a socket or sends real traffic.
* **Parity-shaped export.** :func:`parity_cells` /
  :func:`parity_matrix` export the matrix in the exact
  :class:`.parity.Cell` / :class:`.parity.ParityMatrix` shapes
  (command=feature, surface=route id), so the wave-18 parity gate
  machinery (completeness, gaps, remedies) works over WA routes
  unchanged. Support maps: supported→works, partial→degraded,
  unsupported→platform-limited, unverified→missing (proof owed,
  remedy named).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Iterable, Mapping
from urllib.parse import urlparse

from .route_router import (
    Attempt,
    DuplicateDeliveryError,
    InMemoryDedupeLedger,
    NoRouteError,
    Route,
    RouteHealth,
    RouteResult,
    SendOutcome,
)

__all__ = [
    "Support",
    "WARoute",
    "WA_ROUTES",
    "route_by_id",
    "Feature",
    "FEATURES",
    "feature_by_id",
    "CapabilityCell",
    "MATRIX",
    "cell_for",
    "matrix_errors",
    "RankedRoute",
    "rank_routes",
    "pick_route",
    "explain_pick",
    "make_dedupe_key",
    "execute",
    "FakeTransport",
    "NormalizedJid",
    "normalize_jid",
    "jid_kind",
    "ChannelRef",
    "channel_ref_from_url",
    "message_key",
    "content_spec",
    "sticker_reaction_spec",
    "channel_annotate_spec",
    "relay_spec",
    "bridge_envelope",
    "whatsmeow_sticker_reaction_spec",
    "PROOF_OWED",
    "proof_owed_cells",
    "parity_cells",
    "as_parity_cells",
    "parity_matrix",
    "route_router_routes",
    "ASSOCIATION_TYPE_STICKER_REACTION",
    # wave 28 arena command routes
    "ARENA_WA_COMMANDS", "ARENA_WA_MENU_COMMANDS",
    "ARENA_WA_DEPARTMENT_COMMANDS", "ARENA_WA_ALL_COMMANDS",
    "ARENA_WA_EMPIRE_COMMANDS",
    "ARENA_WA_TOURNAMENT_COMMANDS",
    "arena_wa_tournament_cells",
    "ARENA_WA_CARD_COMMANDS",
    "arena_wa_card_cells",
    "ARENA_WA_DICE_COMMANDS",
    "arena_wa_dice_cells",
    "ARENA_WA_CANARY_COMMANDS",
    "arena_wa_canary_cells",
    "arena_wa_route", "arena_wa_cells",
    "arena_wa_department_cells", "arena_wa_all_cells",
    # wave 28 native interactive buttons
    "interactive_cells", "interactive_render",
]

#: WhatsApp ``MessageAssociation.associationType`` value that marks
#: an associated child message as a sticker reaction/annotation on
#: its parent message (the sticker-annotation verb this wave adds).
ASSOCIATION_TYPE_STICKER_REACTION = 11


class Support(str, Enum):
    SUPPORTED = "supported"
    PARTIAL = "partial"
    UNSUPPORTED = "unsupported"
    UNVERIFIED = "unverified"


_SUPPORT_RANK = {
    Support.SUPPORTED: 0,
    Support.PARTIAL: 1,
    Support.UNVERIFIED: 2,
    Support.UNSUPPORTED: 3,
}

_HEALTH_RANK = {
    RouteHealth.HEALTHY: 0,
    RouteHealth.UNKNOWN: 1,
    RouteHealth.DEGRADED: 2,
    RouteHealth.DOWN: 3,
}


# ── routes ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class WARoute:
    """One WhatsApp connection route, as a capability descriptor.

    ``programmable=False`` marks the official client surface: real
    capability truth, but Devon cannot drive it, so the picker
    excludes it by default. ``available=False`` mirrors
    route_router's not-provisioned convention (Cloud API today).
    """

    id: str                      # route_router route id
    label: str
    transport: str               # baileys | whatsmeow | wa-cloud | official-app
    programmable: bool = True
    available: bool = True
    chat_kinds: frozenset[str] = frozenset(
        {"dm", "group", "channel", "status", "broadcast"})
    cost_per_message: float = 0.0
    base_latency_ms: float = 350.0
    notes: str = ""


WA_ROUTES: tuple[WARoute, ...] = (
    WARoute(
        id="wa-baileys", label="Baileys bridge (Node, own account)",
        transport="baileys", base_latency_ms=450.0,
        notes="full companion-device protocol surface; raw proto "
              "construction via generateWAMessageFromContent + "
              "relayMessage; pacing guard applies (baileys_guard)"),
    WARoute(
        id="wa-whatsmeow", label="whatsmeow bridge (Go, own account)",
        transport="whatsmeow", base_latency_ms=350.0,
        notes="default engine; typed waE2E protos + app-state sync; "
              "raw proto sends possible where no helper exists"),
    WARoute(
        id="wa-cloud", label="WhatsApp Cloud API (official business)",
        transport="wa-cloud", available=False,
        chat_kinds=frozenset({"dm"}),
        cost_per_message=1.0, base_latency_ms=500.0,
        notes="official business messaging: templates + 24h window, "
              "DM only — no groups/status/channels/self-chat. Not "
              "provisioned (route_router wa-cloud row); flip "
              "available when a Cloud number is registered"),
    WARoute(
        id="wa-official", label="Official WhatsApp client (human app)",
        transport="official-app", programmable=False,
        base_latency_ms=0.0,
        notes="capability reference only — what a human in the app "
              "can do. Never picked for an automated send unless "
              "explicitly requested"),
)

_ROUTE_BY_ID = {r.id: r for r in WA_ROUTES}


def route_by_id(route_id: str) -> WARoute:
    try:
        return _ROUTE_BY_ID[route_id]
    except KeyError:
        raise KeyError(
            f"unknown WhatsApp route {route_id!r} "
            f"(known: {', '.join(_ROUTE_BY_ID)})") from None


# ── features ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Feature:
    id: str
    label: str
    description: str
    #: Honest fallback when no route can do the verb — named in
    #: every non-supported parity cell as the remedy.
    fallback: str


def _feature(fid: str, label: str, description: str,
             fallback: str) -> Feature:
    return Feature(id=fid, label=label, description=description,
                   fallback=fallback)


FEATURES: tuple[Feature, ...] = (
    _feature("sticker_save_download", "Sticker save / download",
             "Download an incoming sticker's media and save/re-send "
             "it (steal/save-to-pack shape)",
             "ask the sender for the sticker as a document/image, "
             "or save it in the official app"),
    _feature("sticker_react", "Sticker reaction (associationType 11)",
             "Annotate a message with a sticker via an associated "
             "child message (associationType 11, parentMessageKey)",
             "emoji reaction (reactions feature) or quote-reply "
             "with the sticker as a normal message"),
    _feature("channel_annotate", "Channel post annotation",
             "React to / annotate a WhatsApp channel (newsletter) "
             "post, incl. sticker annotation on the post",
             "emoji channel reaction via newsletterReactMessage, "
             "or discuss the post in a linked group/DM"),
    _feature("reactions", "Emoji reactions",
             "Send/remove an emoji reaction on a message",
             "quote-reply with the emoji as text"),
    _feature("edits", "Message edits",
             "Edit own sent message in place inside the edit window",
             "send a correction follow-up quoting the original"),
    _feature("polls", "Polls",
             "Create a poll and receive votes",
             "numbered options as text/list with reply-to-vote"),
    _feature("view_once", "View-once media",
             "Send view-once photo/video/voice; receive handling",
             "send normal media with an expiry note, or use "
             "disappearing messages for the chat"),
    _feature("lists_buttons", "Lists / buttons (interactive)",
             "Interactive list messages and reply/CTA buttons",
             "numbered text options (parity chunking/pick lines)"),
    _feature("status", "Status post",
             "Post text/media to the status tray (status@broadcast)",
             "post to a channel or group announcement instead"),
    _feature("communities", "Communities",
             "Create/link community announcement + subgroups, "
             "community metadata",
             "plain groups with a pinned index message"),
    _feature("business_catalog", "Business catalog",
             "Read/write the Business catalog and product messages",
             "send product cards as media + text with price lines"),
    _feature("business_labels", "Business labels",
             "Apply/remove chat labels (app-state label association)",
             "Devon-side tags in the contact/group record"),
    _feature("broadcast", "Broadcast lists",
             "Send to a broadcast list (recipients see 1:1 chats)",
             "individual sends paced per recipient, or a channel"),
    _feature("disappearing", "Disappearing messages",
             "Toggle/read ephemeral timer for a chat or group",
             "manual delete-for-everyone inside its window"),
    _feature("pinned", "Pinned messages",
             "Pin/unpin a message in chat (pinInChatMessage)",
             "re-post the content as a group description/index line"),
    _feature("starred", "Starred messages",
             "Star/unstar a message (app-state star action)",
             "Devon-side bookmark in the message store"),
    _feature("voice_speed", "Voice-note playback speed",
             "1.5x/2x playback-speed control for voice notes",
             "re-encode the audio at the target speed and re-send "
             "as a new voice note"),
    _feature("voice_transcription", "Voice-note transcription",
             "Transcript attached to / derived from a voice note",
             "Devon's own transcription pipeline, delivered as a "
             "text follow-up (voice_transport seam)"),
)

_FEATURE_BY_ID = {f.id: f for f in FEATURES}


def feature_by_id(feature_id: str) -> Feature:
    try:
        return _FEATURE_BY_ID[feature_id]
    except KeyError:
        raise KeyError(
            f"unknown WhatsApp feature {feature_id!r} "
            f"(known: {', '.join(_FEATURE_BY_ID)})") from None


# ── capability matrix ─────────────────────────────────────────────────
#
# Evidence is mechanism-level prose (library function / proto /
# Cloud message type / this repo's adapter), never a guessed URL.
# "unverified" = shape believed present, no live proof in this repo.

S = Support.SUPPORTED
P = Support.PARTIAL
U = Support.UNSUPPORTED
V = Support.UNVERIFIED

# feature -> route_id -> (support, evidence)
_TABLE: dict[str, dict[str, tuple[Support, str]]] = {
    "sticker_save_download": {
        "wa-baileys": (S, "downloadMediaMessage on stickerMessage; "
                          "re-send via {sticker: {url}} content; "
                          "sticker_packs.py rides this"),
        "wa-whatsmeow": (S, "Client.Download on the sticker media "
                             "fields; SendMessage with StickerMessage"),
        "wa-cloud": (P, "incoming sticker arrives as media id "
                        "(downloadable); send sticker by media id/"
                        "link; no save-to-pack/favorites concept"),
        "wa-official": (S, "tap sticker to save/add to favorites "
                           "and packs in-app"),
    },
    "sticker_react": {
        "wa-baileys": (P, "no high-level helper; raw proto via "
                          "generateWAMessageFromContent + "
                          "relayMessage: associatedChildMessage "
                          "with associationType 11 + "
                          "parentMessageKey (spec in this module); "
                          "live render proof still owed"),
        "wa-whatsmeow": (V, "waE2E proto is believed to carry "
                            "associated-child/association fields; "
                            "claim-labelled spec builder exists in "
                            "this module (wave 26) but there is no "
                            "bridge helper and no live proof in "
                            "repo — spec alone never promotes a cell",
                         "emoji reaction or quote-reply sticker "
                         "today; proof owed: run the PROOF_OWED "
                         "whatsmeow sticker-react probe on a real "
                         "account and record render receipt before "
                         "any promotion"),
        "wa-cloud": (U, "Cloud reaction messages are emoji-only; "
                        "no associated-message/sticker reaction type"),
        "wa-official": (P, "sticker reactions rolled out in official "
                           "clients in stages (platform_parity "
                           "wa.sticker_reactions: native, rolling); "
                           "account/version dependent — same "
                           "evidence class graded partial for "
                           "official voice transcription and channel "
                           "annotation; degraded, not works, until "
                           "verified on Stephanie's client",
                         "emoji reaction or quote-reply sticker; "
                         "proof owed: confirm the sticker-react "
                         "affordance on Stephanie's official client "
                         "(app version + account) — see PROOF_OWED"),
    },
    "channel_annotate": {
        "wa-baileys": (P, "newsletterReactMessage emoji react is "
                          "wired in whatsapp.py channel_react; "
                          "sticker annotation on a channel post "
                          "rides the associationType-11 spec, "
                          "live proof owed"),
        "wa-whatsmeow": (P, "newsletter reaction send exists in "
                             "whatsmeow's newsletter API surface; "
                             "sticker annotation unverified"),
        "wa-cloud": (U, "Cloud API has no channels/newsletters at all"),
        "wa-official": (P, "emoji reactions on channel posts in-app; "
                           "sticker annotation rollout-dependent "
                           "(see sticker_react)"),
    },
    "reactions": {
        "wa-baileys": (S, "{react: {text, key}} content; empty text "
                          "removes"),
        "wa-whatsmeow": (S, "BuildReaction / ReactionMessage send"),
        "wa-cloud": (S, "type=reaction message with message_id + "
                        "emoji (empty emoji removes)"),
        "wa-official": (S, "long-press react in-app"),
    },
    "edits": {
        "wa-baileys": (S, "{edit: key, text} protocolMessage "
                          "MESSAGE_EDIT; own messages, edit window "
                          "(live_edit.py)"),
        "wa-whatsmeow": (S, "BuildEdit / protocol edit message; "
                             "own messages, edit window"),
        "wa-cloud": (U, "no edit verb in the Cloud messages API"),
        "wa-official": (S, "edit own message inside the window"),
    },
    "polls": {
        "wa-baileys": (S, "{poll: {name, values, selectableCount}} "
                          "pollCreationMessage; votes decrypt via "
                          "poll update aggregation"),
        "wa-whatsmeow": (S, "BuildPollCreation + poll vote decrypt "
                             "helpers"),
        "wa-cloud": (U, "no poll message type; list messages are "
                        "the nearest interactive shape"),
        "wa-official": (S, "create/vote polls in-app"),
    },
    "view_once": {
        "wa-baileys": (P, "send via viewOnce content flag / "
                          "viewOnceMessage wrapper; receiving side "
                          "can still downloadMediaMessage the media "
                          "(companion-device truth, handle with care)"),
        "wa-whatsmeow": (P, "ViewOnceMessage proto send; download "
                             "of received view-once media likewise "
                             "possible at protocol level"),
        "wa-cloud": (U, "no view-once media type in Cloud API"),
        "wa-official": (S, "send/open view-once in-app; no save by "
                           "design"),
    },
    "lists_buttons": {
        "wa-baileys": (P, "listMessage/buttonsMessage + interactive "
                          "specs constructible, but rendering on "
                          "personal accounts is restricted/flaky; "
                          "bridges render first-3 + text overflow "
                          "(parity whatsapp-group evidence)"),
        "wa-whatsmeow": (P, "interactive/list protos sendable; same "
                             "personal-account rendering limits"),
        "wa-cloud": (S, "official interactive list + reply-button "
                        "messages (the supported authoring route)"),
        "wa-official": (P, "renders and taps interactive messages; "
                           "cannot author business lists/buttons "
                           "from a personal account"),
    },
    "status": {
        "wa-baileys": (S, "send to status@broadcast with "
                          "statusJidList audience"),
        "wa-whatsmeow": (S, "send to status@broadcast; group status "
                             "text posts ride this route "
                             "(route_router notes)"),
        "wa-cloud": (U, "no status surface in Cloud API"),
        "wa-official": (S, "post/view status in-app"),
    },
    "communities": {
        "wa-baileys": (P, "community create/link/unlink + metadata "
                          "functions exist (whatsapp_communities.py "
                          "rides the bridge); some admin verbs "
                          "thinner than groups"),
        "wa-whatsmeow": (P, "community group creation/linking via "
                             "group APIs with community flags; "
                             "coverage partial vs app"),
        "wa-cloud": (U, "no groups or communities in Cloud API"),
        "wa-official": (S, "full community admin in-app"),
    },
    "business_catalog": {
        "wa-baileys": (P, "getCatalog/product queries; catalog "
                          "writes ride this engine "
                          "(route_router wa-baileys notes)"),
        "wa-whatsmeow": (U, "whatsmeow implements no catalog API: "
                            "whatsapp.py get_catalog records the Go "
                            "bridge answering its own refusal in "
                            "words, control.py catalog entry and "
                            "runtime_chatops catalog handler record "
                            "the same; catalog rides the Baileys "
                            "business socket only (wave 26 code-"
                            "evidence reclassification)",
                         "route catalog reads/writes over wa-baileys "
                         "(partial) or send product cards as media "
                         "+ text; picker must never choose "
                         "wa-whatsmeow for business_catalog"),
        "wa-cloud": (P, "commerce catalog lives in Meta catalog "
                        "APIs + product messages, not the WA "
                        "Business catalog surface itself"),
        "wa-official": (S, "Business app catalog management"),
    },
    "business_labels": {
        "wa-baileys": (S, "addLabel / chat-label association "
                          "app-state patches"),
        "wa-whatsmeow": (P, "app-state label patches constructible; "
                             "helper coverage thinner than Baileys"),
        "wa-cloud": (U, "no labels concept in Cloud API"),
        "wa-official": (S, "Business app labels"),
    },
    "broadcast": {
        "wa-baileys": (P, "send to <list>@broadcast with participant "
                          "list; list management via app-state; "
                          "pacing/ban guard applies"),
        "wa-whatsmeow": (P, "broadcast-list JID send constructible; "
                             "list CRUD coverage partial"),
        "wa-cloud": (U, "no broadcast lists; template sends are "
                        "per-recipient business messages"),
        "wa-official": (S, "broadcast lists in-app (recipients must "
                           "have the number saved)"),
    },
    "disappearing": {
        "wa-baileys": (S, "ephemeralExpiration on send + group "
                          "disappearing toggle; contextInfo "
                          "expiration reads"),
        "wa-whatsmeow": (S, "SetDisappearingTimer / ephemeral "
                             "message context"),
        "wa-cloud": (U, "no disappearing-message control in Cloud API"),
        "wa-official": (S, "per-chat/group timer in-app"),
    },
    "pinned": {
        "wa-baileys": (S, "pinInChatMessage (type PIN/UNPIN) via "
                          "raw content/relay"),
        "wa-whatsmeow": (P, "PinInChatMessage proto sendable; "
                             "helper coverage partial"),
        "wa-cloud": (U, "no pin verb in Cloud API"),
        "wa-official": (S, "pin/unpin in-app (duration picker)"),
    },
    "starred": {
        "wa-baileys": (P, "app-state star action patch "
                          "(starMessage); read-back via app-state "
                          "sync"),
        "wa-whatsmeow": (P, "app-state star patch constructible; "
                             "helper coverage partial"),
        "wa-cloud": (U, "no starred-messages concept in Cloud API"),
        "wa-official": (S, "star/unstar + starred list in-app"),
    },
    "voice_speed": {
        "wa-baileys": (U, "playback speed is a client-side player "
                          "control; no protocol field to set it — "
                          "only re-encode-and-resend"),
        "wa-whatsmeow": (U, "same protocol truth: no speed field "
                             "on voice-note messages"),
        "wa-cloud": (U, "no playback-speed control in Cloud API"),
        "wa-official": (S, "1.5x/2x playback toggle in-app"),
    },
    "voice_transcription": {
        "wa-baileys": (U, "no native transcript verb on the bridge; "
                          "transcription is Devon's own pipeline"),
        "wa-whatsmeow": (U, "no native transcript verb; same "
                             "own-pipeline truth"),
        "wa-cloud": (U, "no transcription in Cloud API"),
        "wa-official": (P, "in-app voice-note transcripts where "
                           "rolled out (language/account "
                           "dependent)"),
    },
}


@dataclass(frozen=True)
class CapabilityCell:
    feature: str
    route_id: str
    support: Support
    evidence: str
    remedy: str = ""     # fallback; required unless supported


def _build_matrix() -> tuple[CapabilityCell, ...]:
    cells: list[CapabilityCell] = []
    for feature in FEATURES:
        row = _TABLE.get(feature.id, {})
        for route in WA_ROUTES:
            entry = row.get(
                route.id,
                (Support.UNVERIFIED, "no evidence recorded"))
            support, evidence = entry[0], entry[1]
            remedy = entry[2] if len(entry) > 2 else feature.fallback
            cells.append(CapabilityCell(
                feature=feature.id, route_id=route.id,
                support=support, evidence=evidence,
                remedy=("" if support is Support.SUPPORTED
                        else remedy)))
    return tuple(cells)


MATRIX: tuple[CapabilityCell, ...] = _build_matrix()
_CELL_INDEX = {(c.feature, c.route_id): c for c in MATRIX}


def cell_for(feature: str, route_id: str) -> CapabilityCell:
    feature_by_id(feature)
    route_by_id(route_id)
    return _CELL_INDEX[(feature, route_id)]


def matrix_errors() -> tuple[str, ...]:
    """Structural holes: missing/duplicate/unexplained cells."""
    errors: list[str] = []
    seen: dict[tuple[str, str], int] = {}
    for cell in MATRIX:
        key = (cell.feature, cell.route_id)
        seen[key] = seen.get(key, 0) + 1
        if not cell.evidence.strip():
            errors.append(f"unexplained cell {key}")
        if cell.support is not Support.SUPPORTED \
                and not cell.remedy.strip():
            errors.append(f"unremedied {cell.support.value} cell {key}")
    for feature in FEATURES:
        for route in WA_ROUTES:
            n = seen.get((feature.id, route.id), 0)
            if n != 1:
                errors.append(
                    f"cell {feature.id} x {route.id} appears {n} times")
    return tuple(errors)


# ── best-route picker ─────────────────────────────────────────────────


@dataclass(frozen=True)
class RankedRoute:
    route: WARoute
    support: Support
    reason: str


def _health_of(health: Mapping[str, Any] | None,
               route_id: str) -> RouteHealth:
    raw = (health or {}).get(route_id, RouteHealth.UNKNOWN)
    if isinstance(raw, RouteHealth):
        return raw
    try:
        return RouteHealth(str(raw))
    except ValueError:
        return RouteHealth.UNKNOWN


def _rejection(route: WARoute, cell: CapabilityCell, *,
               chat_kind: str | None, health: RouteHealth,
               allow_unverified: bool,
               include_official: bool) -> str | None:
    if not route.programmable and not include_official:
        return "official client surface (not programmable)"
    if not route.available:
        return f"not provisioned ({route.notes})"
    if chat_kind and chat_kind not in route.chat_kinds:
        return (f"cannot serve {chat_kind} chats "
                f"(serves {sorted(route.chat_kinds)})")
    if cell.support is Support.UNSUPPORTED:
        return f"unsupported: {cell.evidence}"
    if cell.support is Support.UNVERIFIED and not allow_unverified:
        return f"unverified (proof owed): {cell.evidence}"
    if health is RouteHealth.DOWN:
        return "route down/cooldown"
    return None


def rank_routes(
    feature: str,
    *,
    chat_kind: str | None = None,
    prefer: Iterable[str] = (),
    health: Mapping[str, Any] | None = None,
    allow_unverified: bool = False,
    include_official: bool = False,
) -> tuple[RankedRoute, ...]:
    """Capable routes for *feature*, best first.

    Order: support grade, owner preference, health, cost, latency,
    route id. A supported route always outranks a partial one —
    preference chooses among equals, it does not downgrade the verb.
    """
    feature_by_id(feature)
    preference = tuple(prefer)
    pref_index = {rid: i for i, rid in enumerate(preference)}
    ranked: list[RankedRoute] = []
    for route in WA_ROUTES:
        cell = cell_for(feature, route.id)
        route_health = _health_of(health, route.id)
        if _rejection(route, cell, chat_kind=chat_kind,
                      health=route_health,
                      allow_unverified=allow_unverified,
                      include_official=include_official) is not None:
            continue
        ranked.append(RankedRoute(
            route=route, support=cell.support,
            reason=f"{cell.support.value}: {cell.evidence}"))
    ranked.sort(key=lambda r: (
        _SUPPORT_RANK[r.support],
        pref_index.get(r.route.id, len(preference) + 1),
        _HEALTH_RANK[_health_of(health, r.route.id)],
        r.route.cost_per_message,
        r.route.base_latency_ms,
        r.route.id,
    ))
    return tuple(ranked)


def explain_pick(feature: str, **kwargs: Any) -> dict[str, Any]:
    """Ranked candidates + per-route rejection reasons (answerable
    'why did this go out over Baileys')."""
    ranked = rank_routes(feature, **kwargs)
    ranked_ids = [r.route.id for r in ranked]
    chat_kind = kwargs.get("chat_kind")
    health = kwargs.get("health")
    rejected: dict[str, str] = {}
    for route in WA_ROUTES:
        if route.id in ranked_ids:
            continue
        reason = _rejection(
            route, cell_for(feature, route.id), chat_kind=chat_kind,
            health=_health_of(health, route.id),
            allow_unverified=bool(kwargs.get("allow_unverified")),
            include_official=bool(kwargs.get("include_official")))
        if reason:
            rejected[route.id] = reason
    return {"feature": feature, "chat_kind": chat_kind,
            "ranked": ranked_ids, "rejected": rejected,
            "fallback": feature_by_id(feature).fallback}


def pick_route(feature: str, **kwargs: Any) -> RankedRoute:
    """The single best route, or NoRouteError naming every loss
    plus the honest fallback."""
    ranked = rank_routes(feature, **kwargs)
    if ranked:
        return ranked[0]
    info = explain_pick(feature, **kwargs)
    reasons = "; ".join(f"{rid}: {why}"
                        for rid, why in info["rejected"].items())
    raise NoRouteError(
        f"no WhatsApp route for {feature}"
        + (f"/{info['chat_kind']}" if info["chat_kind"] else "")
        + f" — {reasons}. Fallback: {info['fallback']}")


# ── dedupe key + failover execution (fake-transport seam) ─────────────


def make_dedupe_key(feature: str, chat_jid: str, *,
                    client_id: str = "",
                    content: Any = None) -> str:
    """Deterministic exactly-once key for one WA verb on one chat.

    Same feature + chat + client id (or content) → same key, so a
    retried annotation dedupes instead of double-reacting. A caller
    with a real client message id passes it; otherwise the content
    hash distinguishes distinct sends.
    """
    feature_by_id(feature)
    jid = normalize_jid(chat_jid).jid if chat_jid else ""
    if client_id:
        material = f"{feature}|{jid}|id:{client_id}"
    else:
        blob = json.dumps(content, sort_keys=True, default=str)
        material = f"{feature}|{jid}|sha256:" + hashlib.sha256(
            blob.encode()).hexdigest()
    return "wa:" + hashlib.sha256(material.encode()).hexdigest()[:40]


def execute(
    feature: str,
    transport: Callable[[WARoute, dict[str, Any]], SendOutcome],
    payload: dict[str, Any] | None = None,
    *,
    dedupe_key: str,
    ledger: Any = None,
    clock: Callable[[], float] = time.monotonic,
    **pick_kwargs: Any,
) -> RouteResult:
    """Run *feature* over the ranked routes via injected transport.

    Failover only on actual (retryable) failure; definitive refusal
    and delivery-unknown stop the chain; the dedupe ledger is
    claimed before the first attempt (route_router laws, WA-ranked
    candidate order). ``transport(route, payload)`` is the bridge /
    fake seam — this module never sends real traffic itself.
    """
    if not dedupe_key:
        raise ValueError("dedupe_key is required (exactly-once)")
    ledger = ledger if ledger is not None else InMemoryDedupeLedger(
        clock=clock)
    claim = ledger.claim(dedupe_key)
    if claim == "done":
        stored = ledger.result(dedupe_key)
        if stored is not None:
            return RouteResult(
                ok=stored.ok, route_id=stored.route_id,
                message_id=stored.message_id,
                attempts=stored.attempts, deduped=True,
                error=stored.error)
        ledger.park_uncertain(dedupe_key, RouteResult(
            ok=False, uncertain=True,
            error="done key with unreadable stored result"))
        raise DuplicateDeliveryError(
            f"dedupe key {dedupe_key!r} is done but its stored "
            "result is unreadable: refusing a second send")
    if claim in ("in_flight", "uncertain"):
        raise DuplicateDeliveryError(
            f"dedupe key {dedupe_key!r} is {claim}: refusing a "
            "second send (reconcile or wait, never duplicate)")

    try:
        ranked = rank_routes(feature, **pick_kwargs)
    except Exception:
        ledger.release(dedupe_key)
        raise
    if not ranked:
        ledger.release(dedupe_key)
        raise NoRouteError(_no_route_message(feature, pick_kwargs))

    attempts: list[Attempt] = []
    for entry in ranked:
        route = entry.route
        started = clock()
        try:
            outcome = transport(route, payload or {})
        except Exception as exc:  # noqa: BLE001 - classified below
            outcome = SendOutcome(
                ok=False, error=f"{type(exc).__name__}: {exc}",
                retryable=bool(getattr(exc, "retryable", True)),
                delivery_unknown=bool(
                    getattr(exc, "delivery_unknown", False)))
        latency_ms = max(0.0, (clock() - started) * 1000.0)
        attempts.append(Attempt(route.id, outcome, latency_ms))
        if outcome.ok:
            result = RouteResult(
                ok=True, route_id=route.id,
                message_id=outcome.message_id,
                attempts=tuple(attempts))
            ledger.complete(dedupe_key, result)
            return result
        if outcome.delivery_unknown:
            result = RouteResult(
                ok=False, route_id=route.id,
                attempts=tuple(attempts), uncertain=True,
                error=(f"delivery unknown via {route.id}: "
                       f"{outcome.error} — failover withheld "
                       "until reconciliation"))
            ledger.park_uncertain(dedupe_key, result)
            return result
        if not outcome.retryable:
            result = RouteResult(
                ok=False, route_id=route.id,
                attempts=tuple(attempts),
                error=(f"definitive refusal via {route.id}: "
                       f"{outcome.error} — no failover"))
            ledger.release(dedupe_key)
            return result
        # Retryable actual failure: the only failover trigger.
    result = RouteResult(
        ok=False, attempts=tuple(attempts),
        error="all capable WhatsApp routes failed (retryable): "
              + "; ".join(f"{a.route_id}: {a.outcome.error}"
                          for a in attempts))
    ledger.release(dedupe_key)
    return result


def _no_route_message(feature: str, pick_kwargs: dict) -> str:
    info = explain_pick(feature, **pick_kwargs)
    reasons = "; ".join(f"{rid}: {why}"
                        for rid, why in info["rejected"].items())
    return (f"no WhatsApp route for {feature} — {reasons}. "
            f"Fallback: {info['fallback']}")


class FakeTransport:
    """Scripted in-memory transport for tests/dry-runs.

    ``script`` maps route id -> SendOutcome (or list of outcomes,
    consumed in order). Unscripted routes succeed with a minted
    message id. Every call is recorded; no real traffic.
    """

    def __init__(self, script: Mapping[str, Any] | None = None):
        self._script: dict[str, list[SendOutcome]] = {}
        for route_id, outcome in (script or {}).items():
            self._script[route_id] = (
                list(outcome) if isinstance(outcome, (list, tuple))
                else [outcome])
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, route: WARoute,
                 payload: dict[str, Any]) -> SendOutcome:
        self.calls.append((route.id, dict(payload)))
        queue = self._script.get(route.id)
        if queue:
            return queue.pop(0)
        return SendOutcome(ok=True,
                           message_id=f"fake-{route.id}-{len(self.calls)}")


# ── JID / LID normalization ───────────────────────────────────────────

_SERVER_KIND = {
    "s.whatsapp.net": "dm",
    "c.us": "dm",
    "lid": "dm",
    "g.us": "group",
    "newsletter": "channel",
    "broadcast": "broadcast",
}


@dataclass(frozen=True)
class NormalizedJid:
    jid: str            # canonical form (device stripped unless kept)
    user: str           # local part without device
    server: str
    device: str = ""    # companion device suffix, "" if none
    kind: str = "dm"    # dm | group | channel | status | broadcast

    @property
    def is_lid(self) -> bool:
        return self.server == "lid"


def jid_kind(jid: str) -> str:
    """Chat kind a JID *is* (protocol truth, cf. whatsapp.py
    ``_kind_for_jid``): newsletter=channel, g.us=group,
    status@broadcast=status."""
    raw = (jid or "").strip()
    if raw == "status@broadcast":
        return "status"
    server = raw.rsplit("@", 1)[-1].lower() if "@" in raw else ""
    return _SERVER_KIND.get(server, "dm")


def normalize_jid(raw: str, *, keep_device: bool = False) -> NormalizedJid:
    """Normalize a phone number / JID / LID to canonical form.

    * bare digits / ``+digits`` → ``<digits>@s.whatsapp.net``
    * ``@c.us`` → ``@s.whatsapp.net`` (same identity, canonical
      domain; whatsapp.py treats the pair as addressing forms)
    * device suffix ``user:12@…`` stripped unless ``keep_device``
    * ``@lid`` preserved as-is — a LID is a privacy identity, never
      rewritten into a phone JID (that would address a different
      person; whatsapp.py wave-18 lesson)
    * group/channel/broadcast servers preserved verbatim
    """
    text = str(raw or "").strip()
    if not text:
        raise ValueError("empty JID")
    if "@" not in text:
        digits = re.sub(r"\D", "", text)
        if not digits:
            raise ValueError(f"not a phone number or JID: {raw!r}")
        return NormalizedJid(jid=f"{digits}@s.whatsapp.net",
                             user=digits, server="s.whatsapp.net",
                             kind="dm")
    local, _, server = text.rpartition("@")
    server = server.strip().lower()
    user, _, device = local.partition(":")
    user = user.strip()
    if server == "c.us":
        server = "s.whatsapp.net"
    canonical_local = f"{user}:{device}" if (keep_device and device) \
        else user
    jid = f"{canonical_local}@{server}"
    kind = "status" if jid == "status@broadcast" else _SERVER_KIND.get(
        server, "dm")
    return NormalizedJid(jid=jid, user=user, server=server,
                         device=device, kind=kind)


@dataclass(frozen=True)
class ChannelRef:
    """A channel reference parsed from a URL/JID.

    Honest shape: a ``whatsapp.com/channel/<code>`` link carries an
    *invite code*, not the channel JID — the JID only exists after
    a bridge resolves the invite (Baileys newsletterMetadata
    'invite', whatsapp.py ``channel_resolve_invite``). So ``jid``
    is set only when the input already was a JID or a resolver
    callback supplied one; otherwise ``needs_resolution`` is True
    and no JID is fabricated from the code.
    """

    invite_code: str = ""
    jid: str = ""
    needs_resolution: bool = False


_CHANNEL_PATH_RE = re.compile(r"/channel/([A-Za-z0-9_-]+)")


def channel_ref_from_url(
    url_or_jid: str,
    *,
    resolver: Callable[[str], str] | None = None,
) -> ChannelRef:
    """Parse a channel URL (or raw newsletter JID) to a ChannelRef.

    ``resolver(invite_code) -> jid`` is the bridge seam; without it
    an invite link stays honestly unresolved.
    """
    text = str(url_or_jid or "").strip()
    if text.endswith("@newsletter"):
        return ChannelRef(jid=normalize_jid(text).jid)
    match = _CHANNEL_PATH_RE.search(urlparse(text).path or text)
    if not match:
        raise ValueError(
            f"not a WhatsApp channel URL or newsletter JID: "
            f"{url_or_jid!r}")
    code = match.group(1)
    if resolver is not None:
        jid = str(resolver(code) or "").strip()
        if jid:
            if not jid.endswith("@newsletter"):
                raise ValueError(
                    f"resolver returned non-channel JID {jid!r}")
            return ChannelRef(invite_code=code,
                              jid=normalize_jid(jid).jid)
    return ChannelRef(invite_code=code, needs_resolution=True)


# ── Baileys payload / envelope builders (pure dicts) ──────────────────


def message_key(remote_jid: str, message_id: str, *,
                from_me: bool = False,
                participant: str = "") -> dict[str, Any]:
    """A WhatsApp MessageKey dict (parentMessageKey shape)."""
    key: dict[str, Any] = {
        "remoteJid": normalize_jid(remote_jid).jid,
        "id": str(message_id),
        "fromMe": bool(from_me),
    }
    if participant:
        key["participant"] = normalize_jid(participant).jid
    return key


def content_spec(kind: str, **fields: Any) -> dict[str, Any]:
    """``generateWAMessageContent``-equivalent content spec.

    Pure dict describing the content a Baileys bridge would build;
    the bridge (or FakeTransport) executes it. Supported kinds:
    text, sticker, reaction, sticker_reaction, poll, edit, pin,
    view_once, list, buttons, interactive, disappearing.
    """
    if kind == "text":
        spec: dict[str, Any] = {"text": str(fields.get("text", ""))}
        if fields.get("mentions"):
            spec["mentions"] = [normalize_jid(m).jid
                                for m in fields["mentions"]]
        return spec
    if kind == "sticker":
        sticker: dict[str, Any] = {"mimetype": "image/webp"}
        if fields.get("url"):
            sticker["url"] = str(fields["url"])
        elif fields.get("media_ref"):
            # Opaque local reference the bridge resolves to a
            # buffer/file; never inline bytes in a spec.
            sticker["mediaRef"] = str(fields["media_ref"])
        else:
            raise ValueError("sticker spec needs url= or media_ref=")
        if fields.get("animated"):
            sticker["isAnimated"] = True
        return {"sticker": sticker}
    if kind == "reaction":
        return {"react": {
            "text": str(fields.get("emoji", "")),
            "key": fields["key"],
        }}
    if kind == "sticker_reaction":
        return sticker_reaction_spec(
            parent_key=fields["key"],
            sticker_url=fields.get("url", ""),
            sticker_media_ref=fields.get("media_ref", ""),
            animated=bool(fields.get("animated")))
    if kind == "poll":
        values = [str(v) for v in fields.get("values", ())]
        if not (2 <= len(values) <= 12):
            raise ValueError("poll needs 2-12 options")
        return {"poll": {
            "name": str(fields.get("name", "")),
            "values": values,
            "selectableCount": int(fields.get("selectable_count", 1)),
        }}
    if kind == "edit":
        return {"edit": fields["key"],
                "text": str(fields.get("text", ""))}
    if kind == "pin":
        return {"pin": fields["key"],
                "type": 2 if fields.get("unpin") else 1}
    if kind == "view_once":
        inner = fields["content"]
        return {"viewOnceMessage": {"message": inner}}
    if kind == "list":
        return {"listMessage": {
            "title": str(fields.get("title", "")),
            "description": str(fields.get("description", "")),
            "buttonText": str(fields.get("button_text", "Options")),
            # SINGLE_SELECT + the <biz> list node are what
            # receivers require (waves 49/68); a spec without
            # listType relays a list clients may drop.
            "listType": 1,
            "sections": list(fields.get("sections", ())),
        }}
    if kind == "buttons":
        # Wave 68: the legacy buttonsMessage form is dead on
        # current clients for unofficial senders (landed as
        # bare text, no buttons, no error). Migrate to the
        # InteractiveMessage NativeFlow quick_reply form the
        # bridges send, biz node beside it at relay time.
        import json as _json

        buttons = list(fields.get("buttons", ()))
        if not (1 <= len(buttons) <= 3):
            raise ValueError("reply buttons cap at 3")
        return {"interactiveMessage": {
            "body": {"text": str(fields.get("text", ""))},
            "nativeFlowMessage": {
                "buttons": [
                    {"name": "quick_reply",
                     "buttonParamsJson": _json.dumps({
                         "id": str(b.get("id", i)),
                         "display_text": str(
                             b.get("text", ""))[:25]})}
                    for i, b in enumerate(buttons)],
                "messageVersion": 3,
            },
        }}
    if kind == "interactive":
        # Typed native-flow spec (wave 28): fields["spec"] is an
        # interactive.InteractiveSpec or BoundInteractive.
        from .interactive import render_baileys
        return render_baileys(fields["spec"])["content"]
    if kind == "disappearing":
        return {"disappearingMessagesInChat": int(
            fields.get("expiration_seconds", 0))}
    raise ValueError(f"unknown content kind {kind!r}")


def sticker_reaction_spec(*, parent_key: dict[str, Any],
                          sticker_url: str = "",
                          sticker_media_ref: str = "",
                          animated: bool = False) -> dict[str, Any]:
    """Sticker-annotation content spec (associationType 11).

    Shape: an ``associatedChildMessage`` wrapping a stickerMessage,
    associated to ``parent_key`` with associationType 11. This is
    the raw-proto spec a Baileys bridge feeds to
    ``generateWAMessageFromContent`` + ``relayMessage`` (no
    high-level Baileys helper exists — see matrix evidence; live
    render proof owed before this cell can read ``supported``).
    """
    sticker = content_spec(
        "sticker", url=sticker_url, media_ref=sticker_media_ref,
        animated=animated)["sticker"]
    return {
        "associatedChildMessage": {
            "message": {"stickerMessage": sticker},
            "messageAssociation": {
                "associationType": ASSOCIATION_TYPE_STICKER_REACTION,
                "parentMessageKey": parent_key,
            },
        }
    }


def channel_annotate_spec(*, channel_jid: str, server_id: str,
                          emoji: str = "",
                          sticker_url: str = "",
                          sticker_media_ref: str = "") -> dict[str, Any]:
    """Channel-post annotation spec.

    Emoji form = the bridge's ``newsletterReactMessage(jid,
    serverId, emoji)`` verb (whatsapp.py ``channel_react``).
    Sticker form = associationType-11 associated child addressed
    to the newsletter JID with the post's server id as parent —
    spec only, live proof owed (matrix: partial).
    """
    jid = normalize_jid(channel_jid).jid
    if not jid.endswith("@newsletter"):
        raise ValueError(f"not a channel JID: {channel_jid!r}")
    if sticker_url or sticker_media_ref:
        parent = {"remoteJid": jid, "id": str(server_id),
                  "fromMe": False}
        return {
            "method": "relayMessage",
            "jid": jid,
            "content": sticker_reaction_spec(
                parent_key=parent, sticker_url=sticker_url,
                sticker_media_ref=sticker_media_ref),
            "serverId": str(server_id),
            "annotation": "sticker",
        }
    return {
        "method": "newsletterReactMessage",
        "jid": jid,
        "serverId": str(server_id),
        "emoji": str(emoji),
        "annotation": "emoji",
    }


def relay_spec(jid: str, content: dict[str, Any], *,
               message_id: str,
               participant: str = "",
               quoted_key: dict[str, Any] | None = None,
               ephemeral_expiration: int = 0,
               timestamp: int | None = None) -> dict[str, Any]:
    """``relayMessage`` envelope spec for a Baileys bridge.

    Names both steps honestly: ``generateWAMessageFromContent``
    builds the proto from ``content`` under ``key``; ``relayMessage``
    ships it to ``jid``. ``message_id`` is the client id (also the
    dedupe anchor — see :func:`make_dedupe_key`).
    """
    target = normalize_jid(jid)
    options: dict[str, Any] = {"messageId": str(message_id)}
    if participant:
        options["participant"] = normalize_jid(participant).jid
    context: dict[str, Any] = {}
    if quoted_key:
        context["stanzaId"] = quoted_key.get("id", "")
        context["participant"] = quoted_key.get("participant", "")
        context["quotedMessageKey"] = quoted_key
    if ephemeral_expiration:
        context["expiration"] = int(ephemeral_expiration)
    message: dict[str, Any] = {
        "key": message_key(target.jid, message_id, from_me=True,
                           participant=participant),
        "message": content,
        "messageTimestamp": int(timestamp if timestamp is not None
                                else time.time()),
    }
    if context:
        message["contextInfo"] = context
    return {
        "generate": "generateWAMessageFromContent",
        "method": "relayMessage",
        "jid": target.jid,
        "chatKind": target.kind,
        "message": message,
        "options": options,
    }


def bridge_envelope(feature: str, route_id: str, chat_jid: str,
                    content: dict[str, Any], *,
                    dedupe_key: str) -> dict[str, Any]:
    """One bridge command envelope (fake-transport payload shape).

    Carries the matrix verdict for the chosen route so a bridge log
    line shows *why* this route was allowed to attempt the verb.
    """
    cell = cell_for(feature, route_id)
    return {
        "cmd": "wa_feature",
        "feature": feature,
        "route": route_id,
        "support": cell.support.value,
        "chat": normalize_jid(chat_jid).jid if chat_jid else "",
        "content": content,
        "dedupeKey": dedupe_key,
    }


# ── wave 26: whatsmeow sticker-react spec + proof-owed registry ───────

def whatsmeow_sticker_reaction_spec(
        *, parent_key: dict[str, Any], sticker_media_ref: str = "",
        sticker_url: str = "", animated: bool = False) -> dict[str, Any]:
    """Claim-labelled whatsmeow-shaped sticker-reaction spec.

    This exists so the live probe (see :data:`PROOF_OWED`) has an exact
    payload to attempt — it is NOT evidence the route works. Field
    names mirror the Baileys association envelope in waE2E-style
    casing and are unverified claims (no whatsmeow helper, no bridge
    verb, no live proof in repo); the cell stays ``unverified`` /
    parity ``missing`` until a real-account probe renders. A bridge
    implementing this must re-verify every field name against the
    whatsmeow proto it ships before sending anything.
    """
    if not sticker_media_ref and not sticker_url:
        raise ValueError("sticker spec needs sticker_media_ref= or sticker_url=")
    sticker: dict[str, Any] = {"mimetype": "image/webp",
                               "isAnimated": bool(animated)}
    if sticker_url:
        sticker["url"] = str(sticker_url)
    else:
        sticker["mediaRef"] = str(sticker_media_ref)
    return {
        "route": "wa-whatsmeow",
        "method": "SendMessage (raw waE2E proto, no helper)",
        "provenance": "unverified claim fields; spec only, not proof",
        "message": {
            "associatedChildMessage": {
                "message": {"stickerMessage": sticker},
                "messageAssociation": {
                    "associationType": ASSOCIATION_TYPE_STICKER_REACTION,
                    "parentMessageKey": parent_key,
                },
            }
        },
        "cell_support": cell_for("sticker_react", "wa-whatsmeow").support.value,
    }


#: Every cell whose grade still owes a live proof, with the exact probe.
#: ``promotion`` states what a passing probe may change the grade to —
#: nothing here promotes itself; a human records the receipt first.
PROOF_OWED: tuple[dict[str, Any], ...] = (
    {
        "feature": "sticker_react", "route_id": "wa-whatsmeow",
        "current": "unverified (parity: missing)",
        "probe": "on a real whatsmeow-bridge account, send "
                 "whatsmeow_sticker_reaction_spec() for a known parent "
                 "message in a test group; confirm the sticker renders "
                 "as a reaction annotation (not a plain message) on an "
                 "official client, and capture the bridge receipt",
        "acceptance": "render confirmed + receipt recorded in repo docs",
        "promotion": "partial (degraded) at most on first proof; "
                     "supported only after repeat + removal path proven",
        "fallback_until_then": "emoji reaction or quote-reply sticker; "
                               "picker excludes this cell by default",
    },
    {
        "feature": "sticker_react", "route_id": "wa-official",
        "current": "partial (parity: degraded)",
        "probe": "Stephanie checks her official WhatsApp client "
                 "(record app version + account type) for a "
                 "sticker-reaction affordance on a message and reports "
                 "present/absent",
        "acceptance": "version-stamped present/absent report recorded",
        "promotion": "supported for that client class if present; "
                     "unsupported-with-fallback if absent on current "
                     "release (never silently works)",
        "fallback_until_then": "emoji reaction or quote-reply sticker",
    },
    {
        "feature": "sticker_react", "route_id": "wa-baileys",
        "current": "partial (parity: degraded)",
        "probe": "send sticker_reaction_spec() via Baileys relayMessage "
                 "on a real account; confirm annotation render on an "
                 "official client + capture receipt",
        "acceptance": "render confirmed + receipt recorded in repo docs",
        "promotion": "supported only with render + removal path proven",
        "fallback_until_then": "emoji reaction or quote-reply sticker",
    },
    {
        "feature": "channel_annotate", "route_id": "wa-baileys",
        "current": "partial (parity: degraded)",
        "probe": "sticker-form channel_annotate_spec() against a real "
                 "channel post; emoji form already wired "
                 "(whatsapp.py channel_react)",
        "acceptance": "sticker annotation render confirmed + receipt",
        "promotion": "supported only for the proven form",
        "fallback_until_then": "emoji channel reaction",
    },
)


def proof_owed_cells() -> tuple[dict[str, Any], ...]:
    """Proof-owed registry joined with live matrix grades (so the
    registry can never silently drift from the cells it describes)."""
    out = []
    for entry in PROOF_OWED:
        cell = cell_for(entry["feature"], entry["route_id"])
        out.append({**entry, "support": cell.support.value,
                    "evidence": cell.evidence, "remedy": cell.remedy})
    return tuple(out)


# ── parity-shaped export ──────────────────────────────────────────────

_VERDICT_BY_SUPPORT = {
    Support.SUPPORTED: "works",
    Support.PARTIAL: "degraded",
    Support.UNSUPPORTED: "platform-limited",
    Support.UNVERIFIED: "missing",
}


def parity_cells() -> tuple[dict[str, Any], ...]:
    """Matrix as parity-cell dicts (command=feature, surface=route).

    Field-for-field the :class:`.parity.Cell` shape; non-works
    cells carry the feature fallback as remedy, per parity law.
    """
    return tuple({
        "command": cell.feature,
        "surface": cell.route_id,
        "verdict": _VERDICT_BY_SUPPORT[cell.support],
        "reason": f"{cell.support.value}: {cell.evidence}",
        "remedy": cell.remedy,
        "probed": False,
    } for cell in MATRIX)


def as_parity_cells() -> tuple[Any, ...]:
    """Real :class:`.parity.Cell` objects (lazy import: parity
    pulls the control registry; this module stays light)."""
    from .parity import Cell, Verdict

    return tuple(Cell(
        command=d["command"], surface=d["surface"],
        verdict=Verdict(d["verdict"]), reason=d["reason"],
        remedy=d["remedy"], probed=d["probed"])
        for d in parity_cells())


def parity_matrix() -> Any:
    """A :class:`.parity.ParityMatrix` over features x WA routes.

    ``completeness_errors()`` is empty by construction; ``gaps()``
    names every partial/unsupported/unverified cell with its
    remedy — the route-level parity gate.
    """
    from .parity import ParityMatrix

    return ParityMatrix(
        commands=tuple(f.id for f in FEATURES),
        surfaces=tuple(r.id for r in WA_ROUTES),
        cells=as_parity_cells())


def route_router_routes(*, cloud_provisioned: bool = False,
                        ) -> tuple[Route, ...]:
    """WA routes as :class:`.route_router.Route` descriptors.

    Capabilities = feature ids the route can attempt (supported or
    partial); unverified/unsupported features are absent, so the
    coarse router can never pick a route for a verb this matrix
    says it cannot (or has not proven it can) do. The official
    client is excluded (not programmable).
    """
    routes: list[Route] = []
    for route in WA_ROUTES:
        if not route.programmable:
            continue
        caps = frozenset(
            cell.feature for cell in MATRIX
            if cell.route_id == route.id and cell.support in (
                Support.SUPPORTED, Support.PARTIAL))
        routes.append(Route(
            id=route.id, platform="whatsapp",
            transport=route.transport, capabilities=caps,
            available=(route.available or
                       (cloud_provisioned
                        and route.id == "wa-cloud")),
            cost_per_message=route.cost_per_message,
            base_latency_ms=route.base_latency_ms,
            chat_kinds=frozenset(
                k for k in route.chat_kinds
                if k in ("dm", "group", "channel")),
            notes=route.notes))
    return tuple(routes)


# ── living-world arena command routes (wave 28) ─────────────────
#
# The 53 arena primaries on WhatsApp: every one is a text
# command in + text reply out (any programmable route); the
# menu-opening kinds additionally render buttons/list where
# the route supports lists_buttons, with the numbered text
# always riding as the body — a route with no interactive
# rendering loses nothing, the member replies with a number
# and arena.binding.handle_arena_menu_text dispatches the same
# leaf a tap would.  Cloud API is DM-only and unprovisioned, so
# group arena traffic never picks it; the official client is a
# capability reference, never a send route.

#: The 53 primaries (pinned against arena catalog + control
#: ARENA_COMMANDS by tests; literal here so this module stays
#: import-light).
ARENA_WA_COMMANDS: tuple[str, ...] = (
    "arena_home", "arena_checkin", "arena_wallet",
    "arena_deposit", "arena_withdraw", "arena_interest",
    "arena_launder", "arena_shield", "arena_work",
    "arena_jobs", "arena_rent", "arena_night", "arena_club",
    "arena_bottle", "arena_party", "arena_spray",
    "arena_hustle", "arena_heist", "arena_heist_start",
    "arena_heist_join", "arena_heist_go", "arena_rob",
    "arena_snitch", "arena_markets", "arena_buy",
    "arena_sell", "arena_portfolio", "arena_property",
    "arena_season", "arena_gov", "arena_citizen",
    "arena_offices", "arena_nominate", "arena_vote",
    "arena_referendum", "arena_tax", "arena_passport",
    "arena_visa", "arena_board", "arena_board_join",
    "arena_board_roll", "arena_board_buy",
    "arena_config",
    "arena_fun", "arena_minigame", "arena_minigame_answer", "arena_streak", "arena_theme", "arena_fun_event", "arena_season_arc", "arena_coop", "arena_duel", "arena_fonts",
    "arena_festival", "arena_chronicle", "arena_world_map", "arena_design_audit",
    "arena_today", "arena_claim", "arena_journey", "arena_poster",
)

#: Wave-30 department primaries on WhatsApp (pinned against
#: arena.departments + control ARENA_DEPARTMENT_COMMANDS).
ARENA_WA_DEPARTMENT_COMMANDS: tuple[str, ...] = (
    'arena_quest', 'arena_quickstart', 'arena_register',
    'arena_paycheck', 'arena_promotion', 'arena_depart', 'arena_return',
    'arena_land', 'arena_districts', 'arena_plots', 'arena_buyland',
    'arena_build', 'arena_buildall', 'arena_giftland', 'arena_sellland',
    'arena_buylisted', 'arena_myplots', 'arena_collectrent',
    'arena_blackmarket', 'arena_landbarons', 'arena_landconfig',
    'arena_combat', 'arena_boss', 'arena_boss_join',
    'arena_boss_strike', 'arena_contracts', 'arena_armoury',
    'arena_hire', 'arena_troops',
    'arena_clash', 'arena_ring', 'arena_ring_join', 'arena_ring_bust',
    'arena_defense', 'arena_jail', 'arena_bail', 'arena_appeal',
    'arena_pardon', 'arena_council', 'arena_decree', 'arena_ticket',
    'arena_bunker', 'arena_safe', 'arena_offshore', 'arena_wire',
    'arena_casino', 'arena_slots', 'arena_odds', 'arena_crash',
    'arena_rich_list', 'arena_news', 'arena_kingmakers', 'arena_world',
    'arena_register_world', 'arena_travel', 'arena_relocate',
    'arena_passport2', 'arena_visa2', 'arena_pass', 'arena_titles'
)
#: Wave-33 Life Sim primaries on WhatsApp (pinned against
#: arena.departments LIFE_KINDS + control ARENA_LIFE_COMMANDS).
ARENA_WA_LIFE_COMMANDS: tuple[str, ...] = (
    'arena_life', 'arena_life_needs', 'arena_life_career',
    'arena_life_study', 'arena_life_gigs', 'arena_life_market',
    'arena_life_home', 'arena_life_business', 'arena_life_transport',
    'arena_life_bank', 'arena_life_missions', 'arena_life_gems',
    'arena_life_politics',
)
#: Wave-49 Empire primaries on WhatsApp (pinned against
#: arena.departments EMPIRE_KINDS + control
#: ARENA_EMPIRE_COMMANDS).  Every reply renders WA
#: buttons/list + numbered fallback; live tap not probed.
ARENA_WA_EMPIRE_COMMANDS: tuple[str, ...] = (
    'arena_empire', 'arena_empire_work', 'arena_empire_paytax',
    'arena_empire_transport', 'arena_empire_garage', 'arena_empire_promotion',
    'arena_empire_quest', 'arena_empire_collect', 'arena_empire_deposit',
    'arena_empire_land', 'arena_empire_auction', 'arena_empire_rentinfo',
    'arena_empire_pass', 'arena_empire_checkout', 'arena_empire_bunker',
    'arena_empire_safe', 'arena_empire_council', 'arena_empire_decree',
    'arena_empire_hub', 'arena_empire_mercenary',
    'arena_empire_vest', 'arena_empire_mine',
    'arena_empire_index', 'arena_empire_bail',
)
#: Wave-51 Championship primaries on WhatsApp (pinned
#: against arena.departments TOURNAMENT_KINDS + control
#: ARENA_TOURNAMENT_COMMANDS).  Every reply renders WA
#: buttons/list + numbered fallback; live tap not probed.
ARENA_WA_TOURNAMENT_COMMANDS: tuple[str, ...] = (
    'arena_tournament', 'arena_tournament_enter',
    'arena_tournament_withdraw', 'arena_tournament_bet',
    'arena_tournament_tactic', 'arena_tournament_bracket',
    'arena_tournament_honours', 'arena_tournament_advance',
)
#: Wave-51 Card Atelier primaries on WhatsApp (pinned
#: against arena.departments CARD_KINDS + control
#: ARENA_CARD_COMMANDS).  Every reply renders WA
#: buttons/list + numbered fallback; wave 52 wired the PNG
#: photo send lane (media head -> bridge send_media,
#: exactly-once, caption + buttons, SVG/text fallback);
#: live photo/tap not probed, cells stay degraded.
ARENA_WA_CARD_COMMANDS: tuple[str, ...] = (
    'arena_land_card', 'arena_rich_list_card',
    'arena_tournament_card',
)
#: Dice table primary on WhatsApp (pinned against
#: arena.departments DICE_KINDS + control
#: ARENA_DICE_COMMANDS).  Every reply renders WA
#: buttons/list + numbered fallback; live tap not probed.
ARENA_WA_DICE_COMMANDS: tuple[str, ...] = (
    'arena_dice',
)
#: Hack-mas canary primary on WhatsApp (pinned against
#: arena.departments CANARY_KINDS + control
#: ARENA_CANARY_COMMANDS).  Every reply renders WA
#: buttons/list + numbered fallback; live tap not probed.
ARENA_WA_CANARY_COMMANDS: tuple[str, ...] = (
    'arena_canary',
)
ARENA_WA_CARNIVAL_COMMANDS: tuple[str, ...] = ('arena_carnival', 'arena_carnival_pass', 'arena_carnival_stalls', 'arena_carnival_games', 'arena_carnival_shows', 'arena_carnival_quest', 'arena_carnival_board', 'arena_carnival_advance')
ARENA_WA_GUILD_COMMANDS: tuple[str, ...] = ('arena_guild', 'arena_guild_found', 'arena_guild_join', 'arena_guild_leave', 'arena_guild_treasury', 'arena_guild_quests', 'arena_guild_war', 'arena_guild_diplomacy', 'arena_guild_board')
ARENA_WA_MOTION_COMMANDS: tuple[str, ...] = ('festival_card', 'arena_moment_card')
ARENA_WA_SAGA_COMMANDS: tuple[str, ...] = (
    'arena_saga', 'arena_saga_choose', 'arena_saga_rep',
    'arena_saga_npc', 'arena_saga_history')
#: Wave-56/57 Living Seasonal primaries (16) on WhatsApp (pinned
#: against arena.departments SEASONAL_KINDS + control
#: ARENA_SEASONAL_COMMANDS).  Every reply renders WA
#: buttons/list + numbered fallback; live tap not probed.
ARENA_WA_SEASONAL_COMMANDS: tuple[str, ...] = (
    'arena_seasonal', 'arena_seasonal_calendar',
    'arena_seasonal_next', 'arena_seasonal_join',
    'arena_seasonal_random', 'arena_seasonal_stage',
    'arena_seasonal_titles', 'arena_seasonal_board',
    'arena_christmas_eve',
    'arena_seasonal_arc', 'arena_seasonal_combo',
    'arena_seasonal_personal', 'arena_seasonal_economy',
    'arena_seasonal_countdown', 'arena_seasonal_chain',
    'arena_seasonal_traditions')
ARENA_WA_FLOOR_COMMANDS: tuple[str, ...] = (
    'arena_floor_crypto', 'arena_floor_forex',
    'arena_floor_stocks', 'arena_floor_buycrypto',
    'arena_floor_sellcrypto', 'arena_floor_trade',
    'arena_floor_portfolio', 'arena_floor_shop',
    'arena_floor_buy', 'arena_floor_buyland',
    'arena_floor_land', 'arena_floor_rent', 'arena_floor_nuke',
    'arena_floor_bunker', 'arena_floor_heal',
    'arena_floor_treatment', 'arena_floor_discharge',
    'arena_floor_support', 'arena_floor_tickets',
    'arena_floor_wallet', 'arena_floor_deposit',
    'arena_floor_withdraw', 'arena_floor_safe',
    'arena_floor_rob', 'arena_floor_shoot', 'arena_floor_fish',
    'arena_floor_mine', 'arena_floor_grant',
    'arena_floor_military', 'arena_floor_hire', 'arena_floor_armoury', 'arena_floor_clash', 'arena_floor_bankheist', 'arena_floor_bail', 'arena_floor_lockdown', 'arena_floor_patrol', 'arena_floor_ngx', 'arena_floor_build', 'arena_floor_paytax', 'arena_floor_lands', 'arena_floor_help', 'arena_floor_menu', 'arena_floor_register', 'arena_floor_daily', 'arena_floor_weekly', 'arena_floor_claim', 'arena_floor_checkin', 'arena_floor_quest', 'arena_floor_work', 'arena_floor_jobs', 'arena_floor_apply', 'arena_floor_loan', 'arena_floor_repay', 'arena_floor_crash', 'arena_floor_rain', 'arena_floor_grab', 'arena_floor_odds', 'arena_floor_matchbet', 'arena_floor_family', 'arena_floor_marry', 'arena_floor_acceptmarry', 'arena_floor_date', 'arena_floor_adopt', 'arena_floor_divorce', 'arena_floor_states', 'arena_floor_gov', 'arena_floor_passport', 'arena_floor_visa', 'arena_floor_fly', 'arena_floor_vote', 'arena_floor_council', 'arena_floor_warden', 'arena_floor_nightshield', 'arena_floor_activeworks', 'arena_floor_postwork', 'arena_floor_dowork', 'arena_floor_cancelwork', 'arena_floor_hangar', 'arena_floor_buyjet', 'arena_floor_buyyacht', 'arena_floor_buyisland', 'arena_floor_crate', 'arena_floor_opencrate', 'arena_floor_lore', 'arena_floor_map', 'arena_floor_shards',
    'arena_floor_notes', 'arena_floor_antibadword', 'arena_floor_addbadword', 'arena_floor_delbadword', 'arena_floor_listbannedwords', 'arena_floor_threads', 'arena_floor_docai', 'arena_floor_emojimix', 'arena_floor_logo', 'arena_floor_define', 'arena_floor_country', 'arena_floor_movieinfo', 'arena_floor_asawo', 'arena_floor_club', 'arena_floor_beg', 'arena_floor_clanshield', 'arena_floor_clanheat', 'arena_floor_rr', 'arena_floor_scamraid', 'arena_floor_rumour', 'arena_floor_lowkey', 'arena_floor_bank', 'arena_floor_cars', 'arena_floor_cashout', 'arena_floor_cf', 'arena_floor_cityheist', 'arena_floor_dare', 'arena_floor_devjoke', 'arena_floor_dice', 'arena_floor_eightball', 'arena_floor_exit', 'arena_floor_flip', 'arena_floor_forcesurrender', 'arena_floor_gameshop', 'arena_floor_guess', 'arena_floor_hack', 'arena_floor_hospital', 'arena_floor_img', 'arena_floor_insurance', 'arena_floor_jail', 'arena_floor_leaderboard', 'arena_floor_livescore', 'arena_floor_loveserver', 'arena_floor_mathgame', 'arena_floor_move', 'arena_floor_nextmatch', 'arena_floor_pardon', 'arena_floor_quoteofday', 'arena_floor_rank', 'arena_floor_roll', 'arena_floor_roseday', 'arena_floor_run', 'arena_floor_scamhunt', 'arena_floor_secrets', 'arena_floor_sell', 'arena_floor_shayari', 'arena_floor_ship', 'arena_floor_spray', 'arena_floor_surrender', 'arena_floor_tictactoe', 'arena_floor_topgamers', 'arena_floor_transfer', 'arena_floor_truth', 'arena_floor_tweet', 'arena_floor_urban', 'arena_floor_settlematch', 'arena_floor_hug', 'arena_floor_kiss', 'arena_floor_slap', 'arena_floor_bite', 'arena_floor_pat', 'arena_floor_poke', 'arena_floor_cuddle', 'arena_floor_dance', 'arena_floor_wave', 'arena_floor_wink', 'arena_floor_blush', 'arena_floor_cry', 'arena_floor_happy', 'arena_floor_sleep', 'arena_floor_smile', 'arena_floor_smug', 'arena_floor_stare', 'arena_floor_tickle', 'arena_floor_punch', 'arena_floor_smack', 'arena_floor_compliment', 'arena_floor_flirt', 'arena_floor_glance', 'arena_floor_goodnight', 'arena_floor_insult', 'arena_floor_roast', 'arena_floor_simp', 'arena_floor_stupid', 'arena_floor_cheers', 'arena_floor_bonk', 'arena_floor_bully', 'arena_floor_cringe', 'arena_floor_facepalm', 'arena_floor_feed', 'arena_floor_handhold', 'arena_floor_highfive', 'arena_floor_kill', 'arena_floor_lick', 'arena_floor_nom', 'arena_floor_pout', 'arena_floor_yeet', 'arena_floor_awoo', 'arena_floor_baka', 'arena_floor_wasted', 'arena_floor_animechar', 'arena_floor_youtubemedia', 'arena_floor_acertijo', 'arena_floor_addcash', 'arena_floor_givecash', 'arena_floor_adv', 'arena_floor_alive', 'arena_floor_animuquote', 'arena_floor_answer', 'arena_floor_antidisrespect', 'arena_floor_antigames', 'arena_floor_blur', 'arena_floor_boooooooot', 'arena_floor_bountydrop', 'arena_floor_claimbounty', 'arena_floor_buyvip', 'arena_floor_cap', 'arena_floor_claimjackpot', 'arena_floor_megajackpot', 'arena_floor_clean', 'arena_floor_coffee', 'arena_floor_confirm', 'arena_floor_cancel', 'arena_floor_dailycap', 'arena_floor_del', 'arena_floor_delvoice', 'arena_floor_forbeslist', 'arena_floor_globallb', 'arena_floor_groupstatus', 'arena_floor_invitebonus', 'arena_floor_iplookup', 'arena_floor_kingmaker', 'arena_floor_kingmakers', 'arena_floor_livematch', 'arena_floor_mathfact', 'arena_floor_sciencefact', 'arena_floor_pelicula', 'arena_floor_ref', 'arena_floor_remove', 'arena_floor_respectwatch', 'arena_floor_reward', 'arena_floor_rvo', 'arena_floor_savestatus', 'arena_floor_score', 'arena_floor_scores', 'arena_floor_speed', 'arena_floor_stackoverflow', 'arena_floor_stsexclude', 'arena_floor_stsinclude', 'arena_floor_switchfake', 'arena_floor_tier', 'arena_floor_vo', 'arena_floor_waste', 'arena_floor_fakemode', 'arena_floor_myschedules', 'arena_floor_schedule', 'arena_floor_unschedule', 'arena_floor_setchannel', 'arena_floor_sniff', 'arena_floor_stealthsend', 'arena_floor_targetregion', 'arena_floor_torchvoice', 'arena_floor_sora', 'arena_floor_purge4h', 'arena_floor_tagnotadmin', 'arena_floor_warnings', 'arena_floor_devonai', 'arena_floor_play', 'arena_floor_leave', 'arena_floor_season', 'arena_floor_heist', 'arena_floor_taxes', 'arena_floor_apk', 'arena_floor_modmake', 'arena_floor_travel', 'arena_floor_buypassport', 'arena_floor_torchpass', 'arena_floor_anticall', 'arena_floor_antichannel', 'arena_floor_antigroupstatus', 'arena_floor_antiviewchannel', 'arena_floor_sellplot', 'arena_floor_giftplot', 'arena_floor_upgrade', 'arena_floor_bridgequeue', 'arena_floor_councilspend',
    'arena_floor_dashboard', 'arena_floor_landmap', 'arena_floor_bridgedrain', 'arena_floor_provision',
    'arena_floor_buybot', 'arena_floor_redeem', 'arena_floor_webdashboard',
    'arena_floor_slots', 'arena_floor_slotodds',
    'arena_floor_embassy', 'arena_floor_appeal', 'arena_floor_stamps', 'arena_floor_travelhistory',
    'arena_floor_mathboard',
    'arena_floor_pres', 'arena_floor_referendum', 'arena_floor_impeach', 'arena_floor_debate',
)
ARENA_WA_ALL_COMMANDS: tuple[str, ...] = \
    ARENA_WA_COMMANDS + ARENA_WA_DEPARTMENT_COMMANDS \
    + ARENA_WA_LIFE_COMMANDS + ARENA_WA_EMPIRE_COMMANDS \
    + ARENA_WA_TOURNAMENT_COMMANDS + ARENA_WA_CARD_COMMANDS \
    + ARENA_WA_DICE_COMMANDS + ARENA_WA_CANARY_COMMANDS \
    + ARENA_WA_CARNIVAL_COMMANDS \
    + ARENA_WA_GUILD_COMMANDS + ARENA_WA_MOTION_COMMANDS \
    + ARENA_WA_SAGA_COMMANDS + ARENA_WA_SEASONAL_COMMANDS \
    + ARENA_WA_FLOOR_COMMANDS
#: Wave-33 Design/UX primaries on WhatsApp (pinned against
#: design_wiring.DESIGN_KINDS + control DESIGN_COMMANDS).
DESIGN_WA_COMMANDS: tuple[str, ...] = (
    'design', 'design_identity', 'design_card', 'design_audit',
    'design_benchmark', 'design_preview', 'design_tokens',
    'design_checklist',
)
DESIGN_WA_MENU_COMMANDS: frozenset[str] = frozenset(
    DESIGN_WA_COMMANDS)

#: Kinds whose reply opens a button/list menu.
ARENA_WA_MENU_COMMANDS: frozenset[str] = frozenset({
    "arena_home", "arena_night", "arena_heist", "arena_gov",
    'arena_boss', 'arena_bunker', 'arena_casino', 'arena_combat',
    'arena_contracts', 'arena_armoury', 'arena_hire',
    'arena_council', 'arena_defense',
    'arena_districts', 'arena_jail', 'arena_land', 'arena_odds',
    'arena_pass', 'arena_quest', 'arena_quickstart', 'arena_ring',
    'arena_safe', 'arena_ticket', 'arena_world', 'arena_life',
    # wave 49: every Empire reply opens its menu
    *ARENA_WA_EMPIRE_COMMANDS,
    # wave 51: every Championship reply opens its menu
    *ARENA_WA_TOURNAMENT_COMMANDS,
    # wave 51: every Card Atelier reply opens its card menu
    *ARENA_WA_CARD_COMMANDS,
    # dice table: every reply opens its stake-button menu
    *ARENA_WA_DICE_COMMANDS, *ARENA_WA_CANARY_COMMANDS,
    # wave 55: carnival/guild/motion/saga replies open menus
    # (missing here, their WA route rendered as plain text);
    # board replies open board_menu incl. refusals
    *ARENA_WA_CARNIVAL_COMMANDS, *ARENA_WA_GUILD_COMMANDS,
    *ARENA_WA_MOTION_COMMANDS, *ARENA_WA_SAGA_COMMANDS,
    *ARENA_WA_SEASONAL_COMMANDS, *ARENA_WA_FLOOR_COMMANDS,
    "arena_board", "arena_board_join", "arena_board_roll",
    "arena_board_buy", "arena_rich_list", "arena_news",
    "arena_kingmakers"})


def arena_wa_route(command: str, *, chat_kind: str = "group",
                   health: Mapping[str, Any] | None = None,
                   prefer: Iterable[str] = ()) -> dict[str, Any]:
    """Best WA route + render shape for one arena command.

    Menu kinds rank by the ``lists_buttons`` matrix (partial on
    both bridges = buttons/list attempted, numbered text as
    body); text kinds rank programmable routes serving the
    chat kind, whatsmeow first (default engine).  Returns the
    pick, ranked candidates, per-route rejections and the
    fallback — never a silent no-route."""
    kind = str(command or "").strip().lower().lstrip("/")
    if kind not in ARENA_WA_ALL_COMMANDS:
        raise KeyError(f"unknown arena command {command!r}")
    menu = kind in ARENA_WA_MENU_COMMANDS
    if menu:
        ranked = rank_routes("lists_buttons",
                             chat_kind=chat_kind,
                             health=health, prefer=prefer)
        explained = explain_pick("lists_buttons",
                                 chat_kind=chat_kind,
                                 health=health, prefer=prefer)
        candidates = [r.route.id for r in ranked]
        support = ranked[0].support.value if ranked else "none"
        rejected = explained["rejected"]
    else:
        candidates = []
        rejected = {}
        for route in WA_ROUTES:
            if not route.programmable:
                rejected[route.id] = \
                    "official client surface (not programmable)"
            elif not route.available:
                rejected[route.id] = \
                    f"not provisioned ({route.notes})"
            elif chat_kind and chat_kind not in route.chat_kinds:
                rejected[route.id] = (
                    f"cannot serve {chat_kind} chats "
                    f"(serves {sorted(route.chat_kinds)})")
            elif _health_of(health, route.id) is RouteHealth.DOWN:
                rejected[route.id] = "route down/cooldown"
            else:
                candidates.append(route.id)
        preference = tuple(prefer)
        candidates.sort(key=lambda rid: (
            preference.index(rid) if rid in preference
            else len(preference) + 1,
            _HEALTH_RANK[_health_of(health, rid)],
            route_by_id(rid).base_latency_ms, rid))
        support = "supported" if candidates else "none"
    card = kind in ARENA_WA_CARD_COMMANDS
    return {
        "command": kind, "chat_kind": chat_kind,
        "route": candidates[0] if candidates else None,
        "candidates": candidates, "rejected": rejected,
        "support": support,
        # wave 52: card replies head with the PNG photo leg
        # (send_media image + caption + buttons, exactly-once);
        # other menu kinds keep buttons/list + numbered
        "render": ("photo+caption+buttons_or_list+numbered"
                   if card else
                   "buttons_or_list+numbered" if menu
                   else "text"),
        "fallback": ("SVG/text card + numbered picks named "
                     "in the reply when raster/route fails; "
                     "reply with a number "
                     "(handle_arena_menu_text dispatches the "
                     "same leaf a tap would); live photo/tap "
                     "proof owed" if card else
                     "numbered text menu; reply with a number "
                     "(handle_arena_menu_text dispatches the "
                     "same leaf a tap would)"),
    }


def _arena_wa_cells_for(commands, menu_kinds=None
                        ) -> tuple[dict[str, Any], ...]:
    cells = []
    for kind in commands:
        menu = kind in (menu_kinds
                        if menu_kinds is not None
                        else ARENA_WA_MENU_COMMANDS)
        for route in WA_ROUTES:
            if not route.programmable:
                verdict, reason = (
                    "platform-limited",
                    "official client renders but Devon cannot "
                    "drive it")
                remedy = "send via wa-whatsmeow/wa-baileys"
            elif not route.available:
                verdict, reason = (
                    "platform-limited",
                    "Cloud API not provisioned; DM-only with "
                    "24h window when it is")
                remedy = ("group arena runs on the bridges; "
                          "cloud joins DM tenants when "
                          "provisioned")
            elif menu:
                cell = cell_for("lists_buttons", route.id)
                verdict = _VERDICT_BY_SUPPORT[cell.support]
                reason = f"menu render: {cell.evidence}"
                remedy = cell.remedy
            else:
                verdict, reason, remedy = (
                    "works",
                    "text command in, text reply out on this "
                    "route", "")
            cells.append({
                "command": kind, "surface": route.id,
                "verdict": verdict, "reason": reason,
                "remedy": remedy, "probed": False})
    return tuple(cells)


def arena_wa_cells() -> tuple[dict[str, Any], ...]:
    """43 core commands x WA routes as parity-shaped cells."""
    return _arena_wa_cells_for(ARENA_WA_COMMANDS)


def arena_wa_department_cells() -> tuple[dict[str, Any], ...]:
    """60 department commands x WA routes, same cell law."""
    return _arena_wa_cells_for(ARENA_WA_DEPARTMENT_COMMANDS)


def arena_wa_all_cells() -> tuple[dict[str, Any], ...]:
    """All arena primaries (core+department+life) x WA routes:
    no missing cell."""
    return _arena_wa_cells_for(ARENA_WA_ALL_COMMANDS)


def arena_wa_life_cells() -> tuple[dict[str, Any], ...]:
    """13 Life Sim commands x WA routes, same cell law."""
    return _arena_wa_cells_for(ARENA_WA_LIFE_COMMANDS)


def arena_wa_empire_cells() -> tuple[dict[str, Any], ...]:
    """19 Empire commands x WA routes, same cell law."""
    return _arena_wa_cells_for(ARENA_WA_EMPIRE_COMMANDS)


def arena_wa_tournament_cells() -> tuple[dict[str, Any], ...]:
    """8 Championship commands x WA routes, same cell law."""
    return _arena_wa_cells_for(ARENA_WA_TOURNAMENT_COMMANDS)


def arena_wa_card_cells() -> tuple[dict[str, Any], ...]:
    """3 Card Atelier commands x WA routes, same cell law.

    Wave 52: the PNG photo lane rides the programmable
    bridges (media head -> send_media image + caption +
    buttons, exactly-once claim, SVG/text fallback named in
    the reply) — annotated on the cells, verdict unchanged
    degraded until a live photo/tap is probed."""
    cells = []
    for cell in _arena_wa_cells_for(ARENA_WA_CARD_COMMANDS):
        cell = dict(cell)
        if cell["verdict"] == "degraded":
            cell["reason"] += (
                "; card PNG photo lane wired code-side "
                "(send_media image + caption + buttons, "
                "exactly-once, SVG/text fallback), live "
                "photo/tap not probed")
            cell["remedy"] = (
                "caption + numbered picks always ride; "
                "photo falls back to the SVG/text card "
                "named in the reply")
        cells.append(cell)
    return tuple(cells)


def arena_wa_dice_cells() -> tuple[dict[str, Any], ...]:
    """1 Dice table command x WA routes, same cell law."""
    return _arena_wa_cells_for(ARENA_WA_DICE_COMMANDS)


def arena_wa_canary_cells() -> tuple[dict[str, Any], ...]:
    """1 Canary command x WA routes, same cell law."""
    return _arena_wa_cells_for(ARENA_WA_CANARY_COMMANDS)


def design_wa_cells() -> tuple[dict[str, Any], ...]:
    """6 Design/UX commands x WA routes, same cell law
    (menu kinds render buttons/list + numbered; compose rides
    a fake sender until live proof)."""
    return _arena_wa_cells_for(
        DESIGN_WA_COMMANDS, DESIGN_WA_MENU_COMMANDS)


def design_wa_route(command: str, *, chat_kind: str = "group",
                    health: Mapping[str, Any] | None = None,
                    prefer: Iterable[str] = ()) -> dict[str, Any]:
    """Best WA route + render shape for one design command."""
    kind = str(command or "").strip().lower().lstrip("/")
    if kind not in DESIGN_WA_COMMANDS:
        raise KeyError(f"unknown design command {command!r}")
    ranked = rank_routes("lists_buttons", chat_kind=chat_kind,
                         health=health, prefer=prefer)
    explained = explain_pick("lists_buttons",
                             chat_kind=chat_kind,
                             health=health, prefer=prefer)
    return {
        "command": kind, "chat_kind": chat_kind,
        "route": ranked[0].route.id if ranked else None,
        "candidates": [r.route.id for r in ranked],
        "rejected": explained["rejected"],
        "support": ranked[0].support.value if ranked else "none",
        "render": "buttons_or_list+numbered",
        "fallback": "numbered text menu; reply with a number "
                    "(handle_arena_menu_text dispatches the "
                    "same design leaf a tap would)",
        "sender": "fake (recorded, not sent; live send owed)",
    }


# ── native interactive buttons (wave 28) ──────────────────────
#
# The fine-grained kind x route matrix lives in
# ``.interactive`` (quick_reply / cta_url / cta_call / cta_copy /
# list / single_select / multi_select / date_time / address /
# payment).  This layer exports it in parity shape and names the
# render each WA route gets, so the lists_buttons feature above
# stops being one coarse cell: quick-reply/list are partial on
# both bridges (implemented, personal-render flaky), CTA and
# native-flow kinds are unverified there (spec only, bridge
# `interactive` verb owed), Cloud supports button/list/cta_url
# officially and cannot author the rest, and every route keeps
# the numbered-text fallback.  No cell claims live proof.

def interactive_cells() -> tuple[dict[str, Any], ...]:
    """Interactive kind x route cells, parity-shaped
    (command=kind, surface=route).  Unverified maps to missing
    (proof owed, remedy named); unsupported is platform-limited
    with the fallback as remedy."""
    from .interactive import INTERACTIVE_CELLS
    verdict = {"supported": "works", "partial": "degraded",
               "unverified": "missing",
               "unsupported": "platform-limited"}
    cells = []
    for (kind, route), (support, evidence, fallback) in \
            sorted(INTERACTIVE_CELLS.items(),
                   key=lambda kv: (kv[0][0].value, kv[0][1])):
        cells.append({
            "command": f"interactive.{kind.value}",
            "surface": route, "verdict": verdict[support],
            "support": support, "reason": evidence,
            "remedy": fallback, "probed": False})
    return tuple(cells)


def interactive_render(spec_or_bound: Any, route_id: str, *,
                       allow_unverified: bool = False) -> dict[str, Any]:
    """Route-checked render for a WA route id: native spec when
    the cells allow it, numbered fallback (named) otherwise.
    ``wa-official`` never renders — it is not programmable."""
    from .interactive import choose_render
    route_by_id(route_id)  # KeyError on unknown route, by design
    return choose_render(spec_or_bound, route_id,
                         allow_unverified=allow_unverified)
