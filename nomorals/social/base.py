"""Platform adapters and the account model.

Owner's account, owner's decision: if the owner says scraping, we scrape.
Transport — official API or scraping — is the owner's choice, not a rule
in this layer.

The second rule: credentials are never stored. ``Account.credentials`` holds a
*reference* into the secret store or an environment variable name. A database that
can be backed up to a git repo must not contain bearer tokens, and this layer is
built on the assumption that it will be.
"""

from __future__ import annotations

import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..core.errors import NoMoralsError, ValidationError

__all__ = [
    "SocialError", "PostResult", "Account", "PlatformAdapter", "PostStatus",
    "ERROR_AUTH", "ERROR_VALIDATION", "ERROR_POLICY", "ERROR_MEDIA",
    "ERROR_QUOTA", "ERROR_TRANSIENT", "ERROR_UNKNOWN", "ERROR_BROWSER",
    "RETRYABLE_ERRORS",
    "classify_http_error",
]


class SocialError(NoMoralsError):
    """A platform rejected us, or we refused to ask it."""


#: Structured error codes for :class:`PostResult.error_code`. Categorized so
#: the scheduler can decide what is retryable: auth/policy/validation are
#: permanent (never retry indefinitely), transient/quota are retriable.
ERROR_AUTH = "auth"             # bad/expired credentials — re-auth, don't retry
ERROR_VALIDATION = "validation"  # content the platform cannot accept
ERROR_POLICY = "policy"        # platform policy / moderation rejection
ERROR_MEDIA = "media"          # media upload/processing failure
ERROR_QUOTA = "quota"          # rate limit / daily cap hit — retry later
ERROR_TRANSIENT = "transient"  # network hiccup, 5xx — safe to retry
ERROR_UNKNOWN = "unknown"
ERROR_BROWSER = "browser"      # browser-rung failure (login wall, site layout
                               # change, breaker open) — never auto-retried:
                               # re-driving a site that just failed can
                               # re-send a DM/publish that already went out

#: Error codes that are worth retrying with backoff.
RETRYABLE_ERRORS = frozenset({ERROR_QUOTA, ERROR_TRANSIENT, ERROR_MEDIA})


class PostStatus:
    QUEUED = "queued"
    SCHEDULED = "scheduled"
    POSTING = "posting"
    POSTED = "posted"
    FAILED = "failed"
    CANCELLED = "cancelled"

    TERMINAL = frozenset({POSTED, FAILED, CANCELLED})


@dataclass
class PostResult:
    """What one platform said about one post."""

    platform: str
    ok: bool
    external_id: str = ""
    url: str = ""
    error: str = ""
    error_code: str = ERROR_UNKNOWN
    status_code: int = 0
    seconds: float = 0.0
    metrics: dict[str, Any] = field(default_factory=dict)
    rate_limit_remaining: int | None = None
    rate_limit_reset: float | None = None

    @property
    def retryable(self) -> bool:
        """True when a retry with backoff has a chance of working.

        Permanent failures (auth, validation, policy) are NOT retryable —
        retrying those indefinitely is how accounts get flagged.
        """
        return not self.ok and self.error_code in RETRYABLE_ERRORS

    def with_error(self, error: str, code: str = ERROR_UNKNOWN) -> "PostResult":
        """Fluent setter: attach a categorized error to a failure result."""
        self.ok = False
        self.error = error
        self.error_code = code
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform, "ok": self.ok, "external_id": self.external_id,
            "url": self.url, "error": self.error, "error_code": self.error_code,
            "retryable": self.retryable, "status_code": self.status_code,
            "seconds": round(self.seconds, 3), "metrics": self.metrics,
            "rate_limit_remaining": self.rate_limit_remaining,
            "rate_limit_reset": self.rate_limit_reset,
        }


def classify_http_error(status_code: int, text: str = "") -> str:
    """Map an HTTP failure to a structured error code. Pure, testable."""
    body = (text or "").lower()
    if status_code in (401, 403):
        if any(k in body for k in ("rate", "limit", "quota", "too many")):
            return ERROR_QUOTA
        return ERROR_AUTH
    if status_code == 429:
        return ERROR_QUOTA
    if status_code in (400, 404, 410, 413, 422):
        if any(k in body for k in ("media", "image", "video", "upload", "processing")):
            return ERROR_MEDIA
        if any(k in body for k in ("policy", "moderation", "violat", "spam", "banned")):
            return ERROR_POLICY
        return ERROR_VALIDATION
    if status_code >= 500:
        return ERROR_TRANSIENT
    if status_code and status_code >= 400:
        return ERROR_UNKNOWN
    return ERROR_TRANSIENT  # no status: network-level failure


@dataclass
class Account:
    """A connected platform account. Holds a credential *reference*, never a secret."""

    platform: str
    handle: str
    id: str = ""
    active: bool = True
    credentials: str = ""
    limits: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.platform:
            raise ValidationError("an account needs a platform", field="platform")
        if not self.handle:
            raise ValidationError("an account needs a handle", field="handle")

    @property
    def posts_per_day(self) -> int:
        """Platform posting ceiling. Defaults conservatively when unset."""
        return int(self.limits.get("posts_per_day", 50))

    @property
    def min_interval(self) -> float:
        """Seconds required between posts. Stops a loop hammering one account."""
        return float(self.limits.get("min_interval_seconds", 30.0))

    @property
    def max_chars(self) -> int:
        return int(self.limits.get("max_chars", 500))

    def resolve_token(self) -> str:
        """Turn the credential reference into a token, without persisting it.

        Accepts ``env:NAME`` or a literal. A literal is supported because a
        single-user local install may reasonably keep the token in its own
        config file, which is not the database and not this repo.
        """
        if not self.credentials:
            return ""
        if self.credentials.startswith("env:"):
            return os.environ.get(self.credentials[4:], "")
        return self.credentials

    def to_row(self) -> dict[str, Any]:
        return {
            "id": self.id, "platform": self.platform, "handle": self.handle,
            "active": int(self.active), "credentials": self.credentials,
            "limits": self.limits, "created_at": self.created_at,
            "metadata": self.metadata,
        }

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "Account":
        import json

        def _decode(raw: Any, default: Any) -> Any:
            if isinstance(raw, (dict, list)) or raw in (None, ""):
                return raw if isinstance(raw, (dict, list)) else default
            try:
                return json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                return default

        return cls(
            id=row["id"], platform=row["platform"], handle=row.get("handle") or "",
            active=bool(row.get("active", 1)), credentials=row.get("credentials") or "",
            limits=_decode(row.get("limits"), {}),
            created_at=float(row.get("created_at") or 0.0),
            metadata=_decode(row.get("metadata"), {}),
        )


class PlatformAdapter(ABC):
    """What a platform integration must provide.

    ``post`` returns a :class:`PostResult` rather than raising for ordinary
    rejections: a 429 or a 403 is an expected outcome that the scheduler must
    record and react to, not an exceptional one.
    """

    name: str = "unknown"
    max_chars: int = 500
    supports_media: bool = False
    #: Media convention: ``post`` receives offered media as the
    #: ``media_paths`` kwarg. An adapter that attaches media reports
    #: the count it actually attached as ``metrics["media_attached"]``
    #: on its PostResult, in the same breath as attaching — the
    #: publish layer records offered-vs-carried from that report and
    #: never assumes an unreported attachment happened.
    supports_thread: bool = False
    #: True when :meth:`post` threads a real in-reply-to linkage from
    #: the ``reply_to`` kwarg (an external post id) — Mastodon's
    #: ``in_reply_to_id``, X's ``reply.in_reply_to_tweet_id``. The
    #: engagement loop (WS3 P8) reads this structurally: a platform
    #: without it gets reply drafts that post standalone and SAY so,
    #: never a pretend thread.
    supports_reply: bool = False
    #: Which id a reply threads onto: ``"post"`` (``reply_to`` is the
    #: post's own id — X, Mastodon, Threads) or ``"comment"``
    #: (``reply_to`` is the COMMENT's id — Instagram and Facebook,
    #: where a reply is a child of the comment, not of the post, and
    #: the API has no reply-to-post call at all). The engagement
    #: loop hands the adapter the right id from this flag, so a
    #: reply draft never carries an id its platform cannot use.
    reply_target: str = "post"

    @abstractmethod
    def post(self, account: Account, content: str, **kwargs: Any) -> PostResult:
        """Publish one post."""

    def delete(self, account: Account, external_id: str) -> PostResult:
        return PostResult(platform=self.name, ok=False, error="delete not supported")

    def metrics(self, account: Account, external_id: str) -> dict[str, Any]:
        """Engagement counts. Optional: not every platform exposes them."""
        return {}

    def read_engagement(
        self, account: Account, external_id: str
    ) -> list[dict[str, Any]]:
        """Replies/comments ON one of the owner's posts (WS3 P8).

        Optional capability, detected structurally exactly like
        :meth:`metrics` — an adapter that does not override this
        cannot produce engagement, and the engagement poll NAMES its
        platform unavailable rather than treating silence as zero.

        Each item is a plain dict: ``item_id`` (the platform's own
        id for the reply/comment — the poll dedups on it),
        ``author`` (display name or handle, surface-safe), ``text``,
        ``kind`` (``"reply"`` | ``"comment"`` | ``"mention"``) and
        ``created_at`` (epoch float, 0 when the platform gives none).

        Contract: RAISE on a failed read. ``[]`` means the read
        succeeded and there is genuinely nothing — a transport or
        tier failure must never masquerade as an empty thread.
        """
        return []

    def read_direct_messages(
        self, account: Account,
    ) -> list[dict[str, Any]]:
        """Inbound direct messages, newest across conversations.

        Optional capability, detected structurally exactly like
        :meth:`read_engagement` — an adapter that does not override
        this has no DM route, and the poll names its platform
        honestly rather than treating silence as an empty inbox.

        Each item is a plain dict in the engagement shape
        (``item_id``, ``author``, ``text``, ``created_at``) with
        ``kind`` set to ``"dm"`` and ``dm_conversation_id`` (the
        platform's conversation id — the poll stores it as the
        item's ``post_external_id`` so a reply draft knows where
        to send). Contract: RAISE on a failed read, same as
        :meth:`read_engagement`.
        """
        return []

    def send_direct_message(
        self, account: Account, conversation_id: str, text: str,
    ) -> PostResult:
        """Send one DM into a conversation (an owner-approved reply).

        Only called for a draft the owner approved through the
        draft queue — never by the poll, never unprompted. The
        default refuses honestly; an adapter that overrides it
        re-derives the recipient from the conversation at send
        time (the other side, never the account itself).
        """
        return PostResult(
            platform=self.name, ok=False,
            error=f"direct messages are not supported on {self.name}")

    def validate(self, content: str) -> str:
        """Reject content this platform cannot accept, before spending a request."""
        if not content or not content.strip():
            raise ValidationError("post content is empty", field="content")
        if len(content) > self.max_chars:
            raise ValidationError(
                f"{self.name} allows {self.max_chars} characters, got {len(content)}",
                field="content",
            )
        return content.strip()

    def health(self, account: Account) -> bool:
        """Cheap credential check. Defaults to 'we have a token'."""
        return bool(account.resolve_token())
