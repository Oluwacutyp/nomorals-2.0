"""Sticker department models, config and errors (wave 25).

The department is multi-tenant by construction: every collection belongs
to a principal (a user, a group, or a channel) and no code path assumes
the system owner is the only user.  Blobs are content-addressed by
sha256 on disk; sqlite holds metadata only -- never base64 payloads.
"""
from __future__ import annotations

import hashlib
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class StickerError(Exception):
    """Base class for every explicit sticker-department failure."""


class QuotaExceededError(StickerError):
    """A save would exceed a collection quota.

    Raised instead of silently evicting anything: the caller decides
    what to delete.  Carries the numbers so reply text can be honest.
    """

    def __init__(self, scope: str, limit_kind: str, limit: int, current: int,
                 attempted: int) -> None:
        self.scope = scope
        self.limit_kind = limit_kind  # "items" | "bytes"
        self.limit = limit
        self.current = current
        self.attempted = attempted
        super().__init__(
            f"collection quota exceeded: {limit_kind} "
            f"current={current} attempted={attempted} limit={limit}; "
            "nothing was evicted or saved")


class PermissionDeniedError(StickerError):
    """Actor may not perform this action on this collection."""


class NotFoundError(StickerError):
    """Sticker / collection / sequence does not exist (in this scope)."""


class CapExceededError(StickerError):
    """Sequence length exceeds the configured cap (both entry paths)."""

    def __init__(self, requested: int, cap: int) -> None:
        self.requested = requested
        self.cap = cap
        super().__init__(
            f"sequence of {requested} exceeds cap {cap}; "
            "raise the owner-configured cap or request fewer")


class TargetBusyError(StickerError):
    """Another sequence is already running against this target."""


class TransportError(StickerError):
    """Injected transport failed; ``retryable`` drives backoff."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        self.retryable = retryable
        super().__init__(message)


class SurfaceKind(str, Enum):
    DM = "dm"
    GROUP = "group"
    CHANNEL = "channel"
    BUSINESS = "business"
    BROADCAST = "broadcast"
    UNKNOWN = "unknown"


class PrincipalKind(str, Enum):
    USER = "user"
    GROUP = "group"
    CHANNEL = "channel"


class Role(str, Enum):
    MEMBER = "member"
    ADMIN = "admin"
    OWNER = "owner"


@dataclass(frozen=True)
class Principal:
    """A tenant: who owns a collection.  ``id`` is a normalized JID/LID
    for users, a group JID for groups, a newsletter JID for channels."""

    kind: PrincipalKind
    id: str

    def __post_init__(self) -> None:
        if not isinstance(self.kind, PrincipalKind):
            raise StickerError("principal kind must be a PrincipalKind")
        if not isinstance(self.id, str) or not self.id.strip() \
                or len(self.id) > 256 or any(
                    c in self.id for c in "\x00/\\ \t\r\n"):
            raise StickerError("principal id is not valid")

    @property
    def scope(self) -> str:
        return f"{self.kind.value}:{self.id}"

    @classmethod
    def parse(cls, scope: str) -> "Principal":
        if not isinstance(scope, str) or ":" not in scope:
            raise StickerError("principal scope is not valid")
        kind, _, ident = scope.partition(":")
        try:
            return cls(PrincipalKind(kind), ident)
        except ValueError:
            raise StickerError("principal scope is not valid") from None


@dataclass(frozen=True)
class Actor:
    """Who is acting right now, with their role in the target scope."""

    id: str  # normalized user JID/LID
    role: Role = Role.MEMBER
    is_system_owner: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip() \
                or len(self.id) > 256:
            raise StickerError("actor id is not valid")
        if not isinstance(self.role, Role):
            raise StickerError("actor role must be a Role")
        if not isinstance(self.is_system_owner, bool):
            raise StickerError("is_system_owner must be a boolean")


@dataclass
class StickerConfig:
    """Owner-configurable department limits.

    ``max_sequence`` defaults to 30 and is enforced on *both* the
    direct API path and the command path (the engine is the authority;
    the command parser pre-checks so the reply can be immediate).
    ``on_cap_exceed`` is ``"reject"`` (explicit error, default) or
    ``"clamp"`` (run at the cap, flagged in result + audit -- never
    silent).  Quotas never evict: exceeding one is an explicit error.
    """

    max_sequence: int = 30
    on_cap_exceed: str = "reject"
    max_items_per_collection: int = 1000
    max_bytes_per_collection: int = 256 * 1024 * 1024
    max_blob_bytes: int = 16 * 1024 * 1024
    min_send_interval_s: float = 0.35
    backoff_base_s: float = 0.5
    backoff_max_s: float = 30.0
    max_step_attempts: int = 4

    def __post_init__(self) -> None:
        for name in ("max_sequence", "max_items_per_collection",
                     "max_bytes_per_collection", "max_blob_bytes",
                     "max_step_attempts"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) \
                    or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name in ("min_send_interval_s", "backoff_base_s",
                     "backoff_max_s"):
            value = getattr(self, name)
            if isinstance(value, bool) \
                    or not isinstance(value, (int, float)) \
                    or value != value or value in (float("inf"),) \
                    or value < 0:
                raise ValueError(f"{name} must be a finite number >= 0")
        if self.on_cap_exceed not in ("reject", "clamp"):
            raise ValueError("on_cap_exceed must be 'reject' or 'clamp'")


@dataclass(frozen=True)
class MediaMeta:
    """Format/animation metadata sniffed from the bytes themselves."""

    format: str  # webp|png|gif|lottie|tgs|jpeg|unknown
    animated: bool = False
    width: int | None = None
    height: int | None = None
    frame_rate: float | None = None
    frame_count: int | None = None
    duration_s: float | None = None
    mime: str = "application/octet-stream"


@dataclass(frozen=True)
class SourceAnnotation:
    """Where a sticker/message came from, incl. channel annotation."""

    surface: SurfaceKind = SurfaceKind.UNKNOWN
    remote_jid: str | None = None
    message_id: str | None = None
    participant: str | None = None
    channel_jid: str | None = None
    channel_name: str | None = None
    from_me: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "surface": self.surface.value,
            "remote_jid": self.remote_jid,
            "message_id": self.message_id,
            "participant": self.participant,
            "channel_jid": self.channel_jid,
            "channel_name": self.channel_name,
            "from_me": self.from_me,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any] | None) -> "SourceAnnotation":
        if d is None:
            return cls()
        if not isinstance(d, dict):
            raise StickerError("source annotation is damaged")
        if not isinstance(d.get("from_me", False), bool):
            raise StickerError("source annotation is damaged")
        for name in ("remote_jid", "message_id", "participant",
                     "channel_jid", "channel_name"):
            if d.get(name) is not None and not isinstance(d.get(name), str):
                raise StickerError("source annotation is damaged")
        try:
            surface = SurfaceKind(d.get("surface", "unknown"))
        except ValueError:
            raise StickerError("source annotation is damaged") from None
        return cls(
            surface=surface,
            remote_jid=d.get("remote_jid"),
            message_id=d.get("message_id"),
            participant=d.get("participant"),
            channel_jid=d.get("channel_jid"),
            channel_name=d.get("channel_name"),
            from_me=d.get("from_me", False),
        )


@dataclass
class Sticker:
    id: str
    scope: str  # Principal.scope of the owning collection tenant
    pack: str
    name: str
    sha256: str
    size: int
    meta: MediaMeta
    tags: tuple[str, ...] = ()
    saved_by: str = ""
    source: SourceAnnotation = field(default_factory=SourceAnnotation)
    created_at: float = field(default_factory=time.time)
    deduped: bool = False  # True when save returned an existing entry

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "scope": self.scope, "pack": self.pack,
            "name": self.name, "sha256": self.sha256, "size": self.size,
            "format": self.meta.format, "animated": self.meta.animated,
            "width": self.meta.width, "height": self.meta.height,
            "tags": list(self.tags), "saved_by": self.saved_by,
            "source": self.source.to_dict(), "created_at": self.created_at,
        }


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def default_home() -> Path:
    """NM_HOME-style home dir (env override, else ~/.nomorals).

    A blank NM_HOME/NOMORALS_HOME seam never means the cwd."""
    import os

    raw = ((os.environ.get("NM_HOME") or "").strip()
           or (os.environ.get("NOMORALS_HOME") or "").strip()
           or "~/.nomorals")
    return Path(raw).expanduser()
