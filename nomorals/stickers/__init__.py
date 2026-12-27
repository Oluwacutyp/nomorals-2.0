"""Sticker department (wave 25): save/list/delete/react, multi-tenant.

A complete standalone department: content-addressed blob store
(sha256, no base64 in DB), per-user/group/channel collections with
named packs, tags and search, animated/Lottie metadata, explicit
quotas (never silent eviction), and a capped, exactly-once,
resumable reaction sequence engine over an injected transport.
Payloads use the Baileys-route association envelope
(``associationType=11`` + ``parentMessageKey``).

Integrator wiring (registry/census/commands surface) is deliberately
not done here; see git history.
"""
from __future__ import annotations

from .commands import DECLARED_ACTIONS, CommandResult, Intent, parse_command
from .identity import (
                       IdentityMap,
                       ResolvedSender,
                       Target,
                       is_lid,
                       normalize_jid,
                       parse_target,
                       resolve_sender,
                       surface_of_jid,
)
from .media import sniff
from .models import (
                       Actor,
                       CapExceededError,
                       MediaMeta,
                       PermissionDeniedError,
                       Principal,
                       PrincipalKind,
                       QuotaExceededError,
                       Role,
                       SourceAnnotation,
                       Sticker,
                       StickerConfig,
                       StickerError,
                       SurfaceKind,
                       TargetBusyError,
                       TransportError,
)
from .payload import (
                       ASSOCIATION_TYPE_STICKER_REACTION,
                       build_emoji_reaction_payload,
                       build_sticker_reaction_payload,
)
from .query import STICKERS_QUERY_ACTIONS, format_stickers_query, stickers_is_write, stickers_query
from .sequence import Clock, ManualClock, SequenceEngine, SequenceResult, SystemClock, cycling_plan
from .service import StickerDepartment
from .store import AuditLog, StickerStore
from .transport import StickerTransport

__all__ = [
    "ASSOCIATION_TYPE_STICKER_REACTION", "Actor", "AuditLog",
    "CapExceededError", "Clock", "CommandResult", "DECLARED_ACTIONS",
    "IdentityMap", "Intent", "ManualClock", "MediaMeta",
    "PermissionDeniedError", "Principal", "PrincipalKind",
    "QuotaExceededError", "ResolvedSender", "Role", "SequenceEngine",
    "SequenceResult", "SourceAnnotation", "Sticker", "StickerConfig",
    "StickerDepartment", "StickerError", "StickerStore",
    "STICKERS_QUERY_ACTIONS", "StickerTransport", "SurfaceKind",
    "SystemClock", "Target",
    "TargetBusyError", "TransportError", "build_emoji_reaction_payload",
    "build_sticker_reaction_payload", "cycling_plan", "is_lid",
    "normalize_jid", "parse_command", "parse_target", "resolve_sender",
    "format_stickers_query", "sniff", "stickers_is_write",
    "stickers_query", "surface_of_jid",
]
