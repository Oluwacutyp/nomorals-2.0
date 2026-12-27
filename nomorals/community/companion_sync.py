"""MTProto roster sync — bot-token primary, companion fallback.

The platform truth this department is built on (wave 17,
corrected): the **HTTP Bot API** cannot list members — a bot on
that surface tracks members only from when it was added,
"inactive" means *last seen by the bot*, and pre-existing
silent members are invisible to it.  But a **bot-token MTProto
session** is a different surface: authenticated as the bot
itself (``api_id``/``api_hash`` provisioned once by whoever
operates Devon's bot application, plus the bot token), it can
call ``channels.getParticipants`` in groups where the bot is
admin, and it receives peer updates (``updateUserName``,
``updateUserStatus``) for peers it knows.  That is the
**primary public route**: any group owner/admin who adds Devon
and promotes her to admin gets roster enumeration — silent
pre-existing members included — with no extra account, no
userbot, and nobody's personal account involved.

On top of enumeration sits the identity-ledger model: a **global
identity ledger** (display-name / username / status-class
history per user, fed by roster syncs and peer updates),
roster-diff detection (joins, leaves, admin changes), and
change announcements — **only into common groups**: groups the
user is actually in, whose admins enabled identity history +
announcements, and where the user has not opted out.  Identity
history is opt-in per group and opt-out per user (per group or
globally); it never announces into a group the user is not in,
and history queries are gated to common, opted-in groups.

The **companion userbot is fallback only**: Devon's own user
account, invited + promoted by the group owner under a recorded
owner consent, used when the bot route cannot enumerate (bot
not admin, application credentials not provisioned, participant
list hidden/incomplete) and the owner opted into it.  Neither
route requires any particular human: group owners/admins are
the principals, remedies name them, and there is no
system-owner parameter anywhere in this module.

Honesty rules, both routes:

* **Hidden members stay unknown.**  ``getParticipants`` can
  return a count larger than the rows it will show (hidden
  participant list, caps, deleted accounts).  Coverage is
  ``complete`` only when enumeration is exhausted, nothing is
  flagged hidden, and the platform count matches the rows;
  otherwise it is partial with the unknown count real (count
  minus known) or ``None`` labelled unknown — never ``0``.
* **Bot-only (HTTP) stays fully functional.**  No MTProto
  provisioning, bot not admin, no companion consent — the
  group keeps working exactly as before and the coverage
  report names what that surface cannot know.  A refused /
  deferred sync never touches the member registry, so bot-only
  coverage is never downgraded by these lanes existing.
* **Privacy by minimisation.**  Registry rows are allow-listed
  (id, name, username, bot/deleted, role, join date, last-seen
  **status class only where privacy exposes it** — hidden
  stays unknown; an exact ``was_online`` is bucketed and
  dropped).  Phone numbers, access hashes, bios and photos
  are dropped on entry, never stored, exported or rendered.
  Application credentials are referenced, never held: this
  module records that ``api_id``/``api_hash`` are provisioned
  (a vault reference), never the hash value.
* **Rate limits are honoured, not routed around.**  Per-group
  sync intervals and page pacing (persisted, restart-proof),
  page/row caps, exponential backoff, and flood-wait honour:
  waited out in full or deferred with a labelled ``retry_at``,
  per account.  Source protocols are read-only (status +
  participant pages; no send/DM/join/dialog enumeration), and
  the companion lane only ever touches owner-consented groups.

Isolation contract (``nomorals.community``): stdlib only, plus
the sibling ``member_registry`` shapes this engine feeds.  No
owner data, no memory/accounts/connectors imports, no network:
MTProto clients live behind the source protocols in the
runtime.

Integrator wiring (runtime owns these call sites):

1. Provision once (bot operator): register the bot application
   (``api_id``/``api_hash``), store the hash + bot token in the
   vault, construct ``BotMtprotoProvisioning(api_id=...,
   api_hash_secret_ref="vault:...", bot_token_secret_ref=...)``
   and a ``BotParticipantSource`` bridging the bot-token
   MTProto client (Telethon ``TelegramClient(...).start(
   bot_token=...)``; ``channels.getParticipants`` with
   ``ChannelParticipantsRecent`` offset paging, merging each
   participant with its user entity; ``get_permissions`` for
   bot status).  Raise :class:`FloodWaitError` with the
   platform's seconds.
2. Per group: nothing to opt into for roster sync beyond
   adding Devon + admin (admins can disable via
   ``GroupSyncPolicyStore.set_policy``).  Identity history /
   announcements are admin opt-ins (e.g. ``/identity on``,
   ``/namechanges on``); ``/identity optout`` records a user
   opt-out.  Companion fallback: owner invites Devon's
   companion account, promotes it, ``/companion on`` records
   the owner grant in ``ConsentStore``.
3. Upkeep (idle lane): ``RosterSyncRouter(bot_engine,
   companion_engine).sync_into_registry(registry, group)`` —
   bot route first, companion only when the bot route cannot
   complete; only real enumerations reach the registry.
   Deliver ``result["announcements"]`` through the bot surface
   (this module never sends).
4. Peer updates: route ``updateUserName`` / ``updateUserStatus``
   from the bot MTProto session to
   ``IdentityLedger.observe_peer_update(update)`` and deliver
   its announcements the same way.
5. Coverage/status: ``router.coverage_report(group,
   registry=registry)`` + :func:`render_coverage`.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol

from nomorals.community.member_registry import (
    DAILY_RECONCILE_INTERVAL_S,
    BotApiLimitedRosterAdapter,
    RosterFetch,
    redact_phone_shaped,
    scrub_phone_text,
)

__all__ = [
    "ALLOWED_SCOPES",
    "BOT_ONLY_LIMITATION",
    "LAST_SEEN_CLASSES",
    "CallableCompanionSource",
    "CompanionPresence",
    "CompanionRosterAdapter",
    "CompanionSourceError",
    "CompanionSyncConfig",
    "CompanionSyncEngine",
    "ConsentError",
    "ConsentRecord",
    "ConsentStore",
    "FloodWaitError",
    "ParticipantPage",
    "ParticipantSource",
    "SyncResult",
    "default_consent_path",
    "normalize_last_seen_class",
    "render_coverage",
    "sanitize_participant",
    "BotMtprotoProvisioning", "BotParticipantPage",
    "BotParticipantSource", "BotPresence",
    "BotMtprotoSyncEngine", "CallableBotParticipantSource",
    "GroupSyncPolicy", "GroupSyncPolicyStore",
    "IdentityLedger", "RosterSyncRouter",
    "AnnouncementOutbox", "MtprotoSessionConfig",
    "MtprotoSessionSource", "RegistrySyncRuntime",
    "classify_mtproto_error",
]

#: The only scopes an owner can grant.  Anything else — mass DM,
#: message scraping, dialog enumeration — is refused at grant
#: time; the engine has no verb that could honour it anyway.
ALLOWED_SCOPES = ("roster", "last_seen_class")

#: Last-seen status classes, coarsest truth the platform
#: exposes.  ``""`` (absent from a row) means hidden/unknown.
LAST_SEEN_CLASSES = ("online", "recently", "last_week",
                     "last_month", "long_ago")

#: The bot-only truth, named wherever coverage is reported
#: without a companion enumeration behind it.
BOT_ONLY_LIMITATION = (
    "bot-only coverage: the HTTP Bot API has no member list "
    "and no last-seen — Devon tracks members from when she "
    "was added, \"inactive\" means last seen by the bot, and "
    "pre-existing silent members cannot be enumerated on "
    "this surface (bot-token MTProto roster sync needs the "
    "bot admin + provisioned application credentials)")

_COMPANION_SOURCE = ("Devon companion account (MTProto "
                     "participants, group-owner consented, "
                     "fallback route)")
_BOT_SOURCE = ("Devon bot MTProto session "
               "(channels.getParticipants, bot admin)")
_DAY_S = 86400.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS consents (
    group_key TEXT PRIMARY KEY,
    companion_user_id TEXT NOT NULL,
    granted_by TEXT NOT NULL,
    granted_by_role TEXT NOT NULL,
    scope_json TEXT NOT NULL DEFAULT '[]',
    granted_at REAL NOT NULL,
    expires_at REAL,
    revoked_at REAL,
    revoked_by TEXT NOT NULL DEFAULT '',
    revoke_reason TEXT NOT NULL DEFAULT '',
    terms_version TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS consent_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    group_key TEXT NOT NULL,
    event TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    actor_role TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_consent_events_group
    ON consent_events(group_key, at);
CREATE TABLE IF NOT EXISTS sync_state (
    group_key TEXT PRIMARY KEY,
    last_attempt_at REAL,
    last_enumeration_at REAL,
    last_outcome TEXT NOT NULL DEFAULT '',
    last_row_count INTEGER,
    last_complete INTEGER,
    updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class ConsentError(ValueError):
    """A grant/revoke that the consent law refuses."""


class CompanionSourceError(RuntimeError):
    """Transient source failure — back off, then retry bounded."""


class FloodWaitError(CompanionSourceError):
    """The platform said wait.  ``seconds`` is honoured in full:
    never retried early, never routed around."""

    def __init__(self, seconds: float, message: str = "") -> None:
        self.seconds = max(0.0, float(seconds))
        super().__init__(
            message or f"flood wait {self.seconds:g}s")


def default_consent_path(data_dir: str | Path | None = None
                         ) -> Path:
    """``<data_dir>/companion-sync.sqlite3``; default data dir is
    ``$NM_HOME/data`` (read at call time, else ``~/.nomorals/
    data``) — the member registry's home family, resolved
    locally so this department stays standalone."""
    if data_dir is not None:
        base = Path(data_dir).expanduser()
    else:
        home = (os.environ.get("NM_HOME") or "").strip() \
            or "~/.nomorals"
        base = Path(home).expanduser() / "data"
    return base / "companion-sync.sqlite3"


# -- last-seen class: privacy-exposed class only, never exact ----

_CLASS_ALIASES = {
    "online": "online",
    "recently": "recently",
    "last_week": "last_week", "lastweek": "last_week",
    "last_month": "last_month", "lastmonth": "last_month",
    "long_ago": "long_ago", "longago": "long_ago",
    # MTProto UserStatus class names, as a bridge may pass them.
    "userstatusonline": "online",
    "userstatusrecently": "recently",
    "userstatuslastweek": "last_week",
    "userstatuslastmonth": "last_month",
    # Hidden / empty / offline-without-timestamp: unknown.
    "hidden": "", "empty": "", "userstatusempty": "",
    "offline": "", "userstatusoffline": "", "unknown": "",
    "none": "", "": "",
}


def _ts(value: Any) -> float | None:
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return out if out > 0 else None


def normalize_last_seen_class(raw: Any, *, now: float,
                             was_online: Any = None) -> str:
    """One member's last-seen **class**, or ``""`` when their
    privacy settings hide it (unknown — never inferred).

    A class the platform exposed passes through normalised.  An
    exact ``was_online`` timestamp, if the bridge hands one over,
    is bucketed into its class here and the exact value dropped
    by the caller: companion sync stores/renders classes only.
    Buckets mirror the platform's own classes (recently ≈ 3d,
    last week ≈ 7d, last month ≈ 30d)."""
    key = str(raw or "").strip().lower().replace("-", "_") \
        .replace(" ", "_")
    if key in _CLASS_ALIASES and _CLASS_ALIASES[key]:
        return _CLASS_ALIASES[key]
    seen = _ts(was_online)
    if seen is not None:
        age = now - seen
        if age < 0:
            return "recently"  # clock skew; never "online"
        if age <= 3 * _DAY_S:
            return "recently"
        if age <= 7 * _DAY_S:
            return "last_week"
        if age <= 30 * _DAY_S:
            return "last_month"
        return "long_ago"
    return _CLASS_ALIASES.get(key, "")


# -- participant rows: allow-list on entry -------------------------

#: Fields a raw participant may carry that must never pass
#: through: counted (for the audit detail) but never kept,
#: stored, exported or rendered.
_SENSITIVE_FIELDS = ("phone", "access_hash", "bio", "about",
                     "photo", "profile_photo", "was_online",
                     "account_last_seen_at", "last_seen_exact")


def _get(raw: Any, *names: str) -> Any:
    for name in names:
        if isinstance(raw, Mapping):
            if raw.get(name) not in (None, ""):
                return raw.get(name)
        else:
            value = getattr(raw, name, None)
            if value not in (None, ""):
                return value
    return None


def _status_raw(raw: Any) -> Any:
    status = _get(raw, "status_kind", "account_last_seen_class",
                  "last_seen_class", "presence")
    if status not in (None, ""):
        return status
    status = _get(raw, "status")
    # A bare membership status (member/admin/left) is not a
    # last-seen class; an MTProto status object/class name is.
    if status is None or isinstance(status, str) and \
            status.strip().lower() in (
                "member", "admin", "administrator", "creator",
                "owner", "left", "kicked", "banned",
                "restricted"):
        return None
    return status if isinstance(status, str) \
        else type(status).__name__


def sanitize_participant(raw: Any, *, now: float,
                         include_last_seen: bool = True
                         ) -> tuple[dict[str, Any] | None, int]:
    """One raw MTProto participant -> one member-registry-shaped
    row, allow-listed.  Returns ``(row, dropped_sensitive)``;
    ``row`` is None when the participant has no usable id.

    Kept: ``user_id``, ``name``, ``username``, ``is_bot``,
    ``deleted``, ``role``, ``joined_at`` (platform join date
    where given) and ``account_last_seen_class`` (class only,
    only where privacy exposes it).  Everything else — phone
    above all — is dropped here and exists nowhere downstream."""
    participant = _get(raw, "participant")
    user = _get(raw, "user")
    uid = _get(raw, "user_id", "id", "participant_id")
    if uid in (None, "") and participant is not None:
        uid = _get(participant, "user_id", "id")
    if uid in (None, "") and user is not None:
        uid = _get(user, "id", "user_id")
    if uid in (None, ""):
        return None, 0
    dropped = sum(1 for name in _SENSITIVE_FIELDS
                  if _get(raw, name) not in (None, ""))
    name = str(_get(raw, "name", "display_name")
               or (_get(user, "name", "display_name")
                   if user is not None else "") or "")
    if not name:
        name = " ".join(filter(None, [
            str(_get(raw, "first_name")
                or (_get(user, "first_name")
                    if user is not None else "") or ""),
            str(_get(raw, "last_name")
                or (_get(user, "last_name")
                    if user is not None else "") or "")])).strip()
    role = str(_get(raw, "role", "participant_role")
               or (_get(participant, "role")
                   if participant is not None else "")
               or (type(participant).__name__
                   if participant is not None else "") or "") \
        .strip().lower()
    if "creator" in role or role in ("owner", "superadmin"):
        role = "owner"
    elif "admin" in role:
        role = "admin"
    elif not role:
        status = str(_get(raw, "status") or "").strip().lower()
        role = {"creator": "owner", "owner": "owner",
                "administrator": "admin",
                "admin": "admin"}.get(status, "member")
    else:
        role = "member"
    row: dict[str, Any] = {
        "user_id": str(uid),
        # A phone number used as a display name/username is
        # dropped like the phone field itself (R56-10).
        "name": redact_phone_shaped(name),
        "username": redact_phone_shaped(str(
            _get(raw, "username")
            or (_get(user, "username")
                if user is not None else "")
            or "").lstrip("@")),
        "is_bot": bool(_get(raw, "is_bot", "bot")
                       or (_get(user, "is_bot", "bot")
                           if user is not None else False)),
        "deleted": bool(_get(raw, "deleted", "account_deleted")
                        or (_get(user, "deleted",
                                 "account_deleted")
                            if user is not None else False)),
        "role": role,
    }
    joined = _ts(_get(raw, "joined_at", "join_date")
                 or (_get(participant, "date", "joined_at")
                     if participant is not None else None))
    if joined is not None:
        row["joined_at"] = joined
    if include_last_seen:
        seen_class = normalize_last_seen_class(
            _status_raw(raw)
            or (_status_raw(user) if user is not None else None),
            now=now,
            was_online=_get(raw, "was_online",
                            "account_last_seen_at")
            or (_get(user, "was_online", "account_last_seen_at")
                if user is not None else None))
        if seen_class:
            row["account_last_seen_class"] = seen_class
    return row, dropped


# -- source protocol: two read verbs, nothing else -----------------

@dataclass
class CompanionPresence:
    """The companion account's standing in one group, as the
    source verifies it right now (never cached into consent)."""

    present: bool
    user_id: str = ""
    is_admin: bool = False
    is_creator: bool = False
    is_bot: bool = False
    username: str = ""

    @classmethod
    def coerce(cls, raw: Any) -> "CompanionPresence":
        if isinstance(raw, cls):
            return raw
        if raw is None:
            return cls(present=False)
        role = str(_get(raw, "role", "status") or "").lower()
        explicit = _get(raw, "present", "is_member", "member")
        return cls(
            present=bool(explicit) if explicit is not None else
            role in ("member", "admin", "administrator",
                     "creator", "owner")
            or _get(raw, "user_id", "id") is not None,
            user_id=str(_get(raw, "user_id", "id") or ""),
            is_admin=bool(_get(raw, "is_admin", "admin")) or role
            in ("admin", "administrator", "creator", "owner"),
            is_creator=bool(_get(raw, "is_creator", "creator"))
            or role in ("creator", "owner"),
            is_bot=bool(_get(raw, "is_bot", "bot")),
            username=str(_get(raw, "username") or "")
            .lstrip("@"))


@dataclass
class ParticipantPage:
    """One page of participants.  ``next_cursor=None`` means the
    enumeration is exhausted; ``roster_total`` is the platform's
    own count where it gives one, else None (unknown)."""

    rows: list[Any] = field(default_factory=list)
    next_cursor: Any = None
    roster_total: int | None = None

    @classmethod
    def coerce(cls, raw: Any) -> "ParticipantPage":
        if isinstance(raw, cls):
            return raw
        if isinstance(raw, Mapping):
            total = raw.get("roster_total",
                            raw.get("member_count"))
            return cls(
                rows=list(raw.get("rows")
                          or raw.get("participants")
                          or raw.get("members") or []),
                next_cursor=raw.get("next_cursor",
                                    raw.get("cursor")),
                roster_total=int(total) if total is not None
                else None)
        if isinstance(raw, (list, tuple)):
            return cls(rows=list(raw))
        raise CompanionSourceError(
            "participant source returned no page")


class ParticipantSource(Protocol):
    """The companion MTProto bridge.  Exactly two read verbs:
    verify the companion's own standing, and page participants
    of one group.  No send, no DM, no join, no dialog list —
    a source cannot be turned into a scraper or a spammer
    through this engine.  Implementations raise
    :class:`FloodWaitError` (with the platform's seconds) and
    :class:`CompanionSourceError` for transient failures."""

    def companion_status(self, group_key: str) -> Any:
        ...

    def fetch_participants(self, group_key: str, *,
                           cursor: Any = None,
                           limit: int = 200) -> Any:
        ...


class CallableCompanionSource:
    """Adapter over two plain callables — the seam the runtime's
    MTProto bridge (and tests) use:
    ``presence_fn(group_key) -> CompanionPresence | mapping`` and
    ``participants_fn(group_key, cursor, limit) -> page``."""

    def __init__(self, presence_fn: Callable[[str], Any],
                 participants_fn: Callable[..., Any]) -> None:
        self._presence_fn = presence_fn
        self._participants_fn = participants_fn

    def companion_status(self, group_key: str) -> Any:
        return self._presence_fn(group_key)

    def fetch_participants(self, group_key: str, *,
                           cursor: Any = None,
                           limit: int = 200) -> Any:
        return self._participants_fn(group_key, cursor=cursor,
                                     limit=limit)


# -- consent: per-group, owner-granted, revocable ------------------

@dataclass
class ConsentRecord:
    group_key: str
    companion_user_id: str
    granted_by: str
    granted_by_role: str
    scope: tuple[str, ...] = ALLOWED_SCOPES
    granted_at: float = 0.0
    expires_at: float | None = None
    revoked_at: float | None = None
    revoked_by: str = ""
    revoke_reason: str = ""
    terms_version: str = ""

    def state(self, now: float) -> str:
        if self.revoked_at is not None:
            return "revoked"
        if self.expires_at is not None and now >= self.expires_at:
            return "expired"
        return "active"

    def to_dict(self, now: float) -> dict[str, Any]:
        return {"group_key": self.group_key,
                "state": self.state(now),
                "companion_user_id": self.companion_user_id,
                "granted_by_role": self.granted_by_role,
                "scope": list(self.scope),
                "granted_at": self.granted_at,
                "expires_at": self.expires_at,
                "revoked_at": self.revoked_at}


class ConsentStore:
    """Durable per-tenant consent + sync-state store (sqlite,
    WAL).  Holds consent records, an append-only consent audit,
    sync timestamps/counts and the account-level flood gate.
    Holds **no member rows** — minimisation is structural."""

    def __init__(self, data_dir: str | Path | None = None, *,
                 path: str | Path | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._path = Path(path).expanduser() if path is not None \
            else default_consent_path(data_dir)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self._path),
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)
        self._db.commit()

    @property
    def path(self) -> Path:
        return self._path

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- grant / revoke -------------------------------------------

    def grant(self, group_key: str, *, granted_by: str,
              granted_by_role: str, companion_user_id: str,
              companion_invited_and_admin_ack: bool = False,
              scope: Iterable[str] = ALLOWED_SCOPES,
              expires_at: float | None = None,
              terms_version: str = "1",
              at: float | None = None) -> ConsentRecord:
        """Record the group owner's grant.  Owner only — an
        admin, a member, and the system owner acting as system
        owner cannot consent for someone else's group.  The
        owner acknowledges they invited Devon's companion
        account and promoted it to admin; presence is then
        verified against the platform before every sync, so the
        acknowledgement is a record, not the proof."""
        now = self._clock() if at is None else float(at)
        group = str(group_key or "").strip()
        grantor = str(granted_by or "").strip()
        companion = str(companion_user_id or "").strip()
        role = str(granted_by_role or "").strip().lower()
        if not group or not grantor or not companion:
            raise ConsentError(
                "consent needs a group, the granting owner and "
                "the companion account id")
        if role not in ("owner", "creator"):
            raise ConsentError(
                "only the group's own owner can grant companion "
                f"sync (got role {role or 'unknown'!r}); admins "
                "can revoke, and nobody outside the group — "
                "including the system owner — can consent for it")
        if companion == grantor:
            raise ConsentError(
                "the companion must be Devon's own account, not "
                "the group owner's account")
        if not companion_invited_and_admin_ack:
            raise ConsentError(
                "grant requires the owner to acknowledge they "
                "invited Devon's companion account into the "
                "group and promoted it to admin")
        wanted = tuple(dict.fromkeys(
            str(s).strip().lower() for s in scope if str(s).strip()))
        refused = [s for s in wanted if s not in ALLOWED_SCOPES]
        if refused:
            raise ConsentError(
                f"scope(s) {refused} are never grantable — "
                f"companion sync is read-only roster sync "
                f"({', '.join(ALLOWED_SCOPES)}); no mass DM, no "
                "message scraping, no dialog enumeration")
        if "roster" not in wanted:
            raise ConsentError(
                "companion consent must include the 'roster' "
                "scope — it is the purpose of the grant")
        if expires_at is not None and float(expires_at) <= now:
            raise ConsentError("consent expiry is in the past")
        record = ConsentRecord(
            group_key=group, companion_user_id=companion,
            granted_by=grantor, granted_by_role="owner",
            scope=wanted, granted_at=now,
            expires_at=(float(expires_at)
                        if expires_at is not None else None),
            terms_version=str(terms_version or ""))
        with self._lock:
            prior = self._row(group)
            event = "granted" if prior is None else (
                "regranted" if prior["revoked_at"] is not None
                else "superseded")
            self._db.execute(
                "INSERT INTO consents (group_key,"
                " companion_user_id, granted_by, granted_by_role,"
                " scope_json, granted_at, expires_at, revoked_at,"
                " revoked_by, revoke_reason, terms_version,"
                " updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(group_key) DO UPDATE SET"
                " companion_user_id=excluded.companion_user_id,"
                " granted_by=excluded.granted_by,"
                " granted_by_role=excluded.granted_by_role,"
                " scope_json=excluded.scope_json,"
                " granted_at=excluded.granted_at,"
                " expires_at=excluded.expires_at,"
                " revoked_at=NULL, revoked_by='',"
                " revoke_reason='',"
                " terms_version=excluded.terms_version,"
                " updated_at=excluded.updated_at",
                (group, companion, grantor, "owner",
                 json.dumps(list(wanted)), now, record.expires_at,
                 None, "", "", record.terms_version, now))
            self._event(group, event, grantor, "owner",
                        "scope=" + ",".join(wanted), now)
            self._db.commit()
        return record

    def revoke(self, group_key: str, *, revoked_by: str,
               revoked_by_role: str, reason: str = "",
               at: float | None = None) -> dict[str, Any]:
        """Stop companion sync for a group.  Stopping is easy on
        purpose: the group's owner **or any admin** can revoke.
        Idempotent — revoking an absent/revoked consent is a
        labelled no-op, never an error into a command lane."""
        now = self._clock() if at is None else float(at)
        group = str(group_key or "").strip()
        role = str(revoked_by_role or "").strip().lower()
        if role not in ("owner", "creator", "admin",
                        "administrator"):
            raise ConsentError(
                "only the group's owner or an admin can revoke "
                "companion sync")
        with self._lock:
            prior = self._row(group)
            if prior is None:
                return {"group_key": group, "revoked": False,
                        "state": "absent",
                        "note": "no companion consent on record"}
            if prior["revoked_at"] is not None:
                return {"group_key": group, "revoked": False,
                        "state": "revoked",
                        "note": "already revoked"}
            self._db.execute(
                "UPDATE consents SET revoked_at=?, revoked_by=?,"
                " revoke_reason=?, updated_at=? WHERE group_key=?",
                (now, str(revoked_by or ""), str(reason or ""),
                 now, group))
            self._event(group, "revoked", str(revoked_by or ""),
                        "owner" if role in ("owner", "creator")
                        else "admin", str(reason or ""), now)
            self._db.commit()
        return {"group_key": group, "revoked": True,
                "state": "revoked", "revoked_at": now}

    # -- reads ------------------------------------------------------

    def _row(self, group_key: str) -> sqlite3.Row | None:
        return self._db.execute(
            "SELECT * FROM consents WHERE group_key=?",
            (group_key,)).fetchone()

    @staticmethod
    def _record(row: sqlite3.Row) -> ConsentRecord:
        return ConsentRecord(
            group_key=row["group_key"],
            companion_user_id=row["companion_user_id"],
            granted_by=row["granted_by"],
            granted_by_role=row["granted_by_role"],
            scope=tuple(json.loads(row["scope_json"] or "[]")),
            granted_at=float(row["granted_at"]),
            expires_at=row["expires_at"],
            revoked_at=row["revoked_at"],
            revoked_by=row["revoked_by"] or "",
            revoke_reason=row["revoke_reason"] or "",
            terms_version=row["terms_version"] or "")

    def consent(self, group_key: str) -> ConsentRecord | None:
        with self._lock:
            row = self._row(str(group_key))
            return self._record(row) if row is not None else None

    def active_consent(self, group_key: str, *,
                       at: float | None = None
                       ) -> ConsentRecord | None:
        now = self._clock() if at is None else float(at)
        record = self.consent(group_key)
        if record is None or record.state(now) != "active":
            return None
        return record

    def consented_groups(self, *, at: float | None = None
                         ) -> list[str]:
        """Groups with an active owner grant — the *only* list
        the engine ever iterates.  Never the account's dialogs."""
        now = self._clock() if at is None else float(at)
        with self._lock:
            rows = self._db.execute(
                "SELECT group_key FROM consents"
                " WHERE revoked_at IS NULL"
                " AND (expires_at IS NULL OR expires_at > ?)"
                " ORDER BY group_key", (now,)).fetchall()
        return [str(r["group_key"]) for r in rows]

    def consent_events(self, group_key: str
                       ) -> list[dict[str, Any]]:
        """This tenant's consent audit only."""
        with self._lock:
            rows = self._db.execute(
                "SELECT event, actor_role, detail, at FROM"
                " consent_events WHERE group_key=?"
                " ORDER BY id", (str(group_key),)).fetchall()
        return [dict(r) for r in rows]

    def _event(self, group: str, event: str, actor: str,
               role: str, detail: str, at: float) -> None:
        self._db.execute(
            "INSERT INTO consent_events (group_key, event, actor,"
            " actor_role, detail, at) VALUES (?,?,?,?,?,?)",
            (group, event, actor, role, detail, at))

    # -- sync state + flood gate ------------------------------------

    def sync_state(self, group_key: str) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM sync_state WHERE group_key=?",
                (str(group_key),)).fetchone()
        if row is None:
            return {"group_key": str(group_key),
                    "last_attempt_at": None,
                    "last_enumeration_at": None,
                    "last_outcome": "", "last_row_count": None,
                    "last_complete": None}
        return {"group_key": row["group_key"],
                "last_attempt_at": row["last_attempt_at"],
                "last_enumeration_at": row["last_enumeration_at"],
                "last_outcome": row["last_outcome"] or "",
                "last_row_count": row["last_row_count"],
                "last_complete": (None
                                  if row["last_complete"] is None
                                  else bool(row["last_complete"]))}

    def record_sync(self, group_key: str, *, outcome: str,
                    at: float, enumerated: bool = False,
                    row_count: int | None = None,
                    complete: bool | None = None) -> None:
        """Timestamps/counts/outcome only — no member data."""
        with self._lock:
            prior = self.sync_state(group_key)
            self._db.execute(
                "INSERT INTO sync_state (group_key,"
                " last_attempt_at, last_enumeration_at,"
                " last_outcome, last_row_count, last_complete,"
                " updated_at) VALUES (?,?,?,?,?,?,?)"
                " ON CONFLICT(group_key) DO UPDATE SET"
                " last_attempt_at=excluded.last_attempt_at,"
                " last_enumeration_at="
                "  excluded.last_enumeration_at,"
                " last_outcome=excluded.last_outcome,"
                " last_row_count=excluded.last_row_count,"
                " last_complete=excluded.last_complete,"
                " updated_at=excluded.updated_at",
                (str(group_key), at,
                 at if enumerated
                 else prior["last_enumeration_at"],
                 outcome,
                 row_count if enumerated
                 else prior["last_row_count"],
                 (None if complete is None else int(complete))
                 if enumerated else (
                     None if prior["last_complete"] is None
                     else int(prior["last_complete"])),
                 at))
            self._db.commit()

    def flood_until(self, key: str = "flood_until") -> float:
        """Account-level flood gate (persisted): the account
        may not be used at all before this time.  ``key``
        separates accounts (companion vs bot MTProto session):
        a flood-wait on one never blocks the other."""
        with self._lock:
            row = self._db.execute(
                "SELECT value FROM meta WHERE key=?",
                (key,)).fetchone()
        return float(row["value"]) if row is not None else 0.0

    def set_flood_until(self, until: float,
                        key: str = "flood_until") -> float:
        with self._lock:
            current = self.flood_until(key)
            until = max(current, float(until))
            self._db.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE"
                " SET value=excluded.value", (key, repr(until)))
            self._db.commit()
        return until

    def doctor(self, *, at: float | None = None) -> dict[str, Any]:
        """Aggregate health: counts by consent state, flood gate.
        No group keys, no member data."""
        now = self._clock() if at is None else float(at)
        with self._lock:
            rows = self._db.execute(
                "SELECT revoked_at, expires_at FROM consents"
            ).fetchall()
        states = {"active": 0, "revoked": 0, "expired": 0}
        for row in rows:
            if row["revoked_at"] is not None:
                states["revoked"] += 1
            elif row["expires_at"] is not None \
                    and now >= row["expires_at"]:
                states["expired"] += 1
            else:
                states["active"] += 1
        return {"consents": states,
                "flood_until": self.flood_until() or None,
                "flooded": self.flood_until() > now}


# -- sync engine -----------------------------------------------------

@dataclass
class CompanionSyncConfig:
    """Pacing + caps.  Defaults are deliberately gentle: this
    lane is periodic upkeep, never a scrape."""

    page_size: int = 200
    max_rows_per_sync: int = 10_000
    max_pages_per_sync: int = 100
    min_sync_interval_s: float = DAILY_RECONCILE_INTERVAL_S
    min_page_interval_s: float = 1.0
    max_flood_retries: int = 2
    #: A flood-wait longer than this defers the sync (labelled
    #: retry_at) instead of parking the upkeep lane in a sleep.
    flood_wait_sleep_cap_s: float = 120.0
    max_transient_retries: int = 2
    backoff_base_s: float = 2.0
    backoff_cap_s: float = 60.0

    def validated(self) -> "CompanionSyncConfig":
        self.page_size = max(1, min(int(self.page_size), 1000))
        self.max_rows_per_sync = max(1, int(self.max_rows_per_sync))
        self.max_pages_per_sync = max(1, int(self.max_pages_per_sync))
        self.min_sync_interval_s = max(
            0.0, float(self.min_sync_interval_s))
        self.min_page_interval_s = max(
            0.0, float(self.min_page_interval_s))
        self.max_flood_retries = max(0, int(self.max_flood_retries))
        self.max_transient_retries = max(
            0, int(self.max_transient_retries))
        return self


@dataclass
class SyncResult:
    """One sync attempt's honest result.  ``rows`` are sanitised
    member-registry-shaped rows and are non-empty only for
    ``synced`` / ``truncated`` outcomes; every refusal,
    deferral and mid-sync revocation carries no rows, so
    nothing partial or unconsented can leak downstream."""

    group_key: str
    outcome: str
    rows: list[dict[str, Any]] = field(default_factory=list)
    complete: bool = False
    truncated: bool = False
    roster_total: int | None = None
    admin_ids: set[str] = field(default_factory=set)
    owner_ids: set[str] = field(default_factory=set)
    limitation: str = ""
    error: str = ""
    remedy: str = ""
    retry_at: float | None = None
    pages: int = 0
    skipped_rows: int = 0
    dropped_sensitive_fields: int = 0
    flood_waits_honoured_s: float = 0.0
    at: float = 0.0
    #: "bot_mtproto" (primary) or "companion" (fallback).
    route: str = "companion"
    #: Roster-diff / identity changes detected by this sync
    #: (internal: carries user ids for the runtime's log).
    changes: list[dict[str, Any]] = field(default_factory=list)
    #: Ready-to-deliver announcements, common groups only:
    #: [{"group_key", "kind", "text"}].  This module never sends.
    announcements: list[dict[str, Any]] = field(
        default_factory=list)

    @property
    def available(self) -> bool:
        return self.outcome in ("synced", "truncated")

    @property
    def mode(self) -> str:
        if not self.available:
            return "bot_only"
        return "bot_mtproto" if self.route == "bot_mtproto" \
            else "companion"

    def roster_fetch(self) -> RosterFetch:
        """The member-registry fetch shape.  Unavailable results
        name the bot-only limitation; ``sync_into_registry``
        nevertheless withholds them from the registry so
        bot-only coverage is left exactly as it was."""
        if self.available:
            return RosterFetch(
                available=True, rows=list(self.rows),
                source=(_BOT_SOURCE
                        if self.route == "bot_mtproto"
                        else _COMPANION_SOURCE),
                complete=self.complete,
                truncated=self.truncated,
                roster_total=self.roster_total,
                admin_ids=set(self.admin_ids),
                owner_ids=set(self.owner_ids),
                limitation=self.limitation)
        return RosterFetch(
            available=False, source="companion sync unavailable",
            complete=False, roster_total=None,
            limitation=self.limitation or BOT_ONLY_LIMITATION,
            error=self.error or self.outcome)

    def to_dict(self) -> dict[str, Any]:
        """Counts and labels only — never member rows/ids."""
        return {"group_key": self.group_key,
                "outcome": self.outcome, "mode": self.mode,
                "route": self.route,
                "change_kinds": [c.get("kind", "")
                                 for c in self.changes],
                "announcement_count": len(self.announcements),
                "available": self.available,
                "row_count": len(self.rows),
                "complete": self.complete,
                "truncated": self.truncated,
                "roster_total": self.roster_total,
                "limitation": self.limitation,
                "error": self.error, "remedy": self.remedy,
                "retry_at": self.retry_at, "pages": self.pages,
                "skipped_rows": self.skipped_rows,
                "flood_waits_honoured_s":
                    self.flood_waits_honoured_s,
                "at": self.at}


class CompanionSyncEngine:
    """Consent-gated, paced roster sync over a participant
    source.  Clock and sleeper are injectable; the engine never
    sleeps past a flood cap and never calls the source for a
    group without active owner consent."""

    def __init__(self, source: ParticipantSource,
                 store: ConsentStore, *,
                 config: CompanionSyncConfig | None = None,
                 identity: "IdentityLedger | None" = None,
                 clock: Callable[[], float] = time.time,
                 sleeper: Callable[[float], None] = time.sleep
                 ) -> None:
        self._source = source
        self.store = store
        self.identity = identity
        self.config = (config or CompanionSyncConfig()).validated()
        self._clock = clock
        self._sleep = sleeper
        self._last_source_call_at: float | None = None
        self._lock = threading.RLock()

    # -- pacing -----------------------------------------------------

    def _pace(self) -> None:
        """Minimum interval between source calls (page fetches
        and presence checks alike)."""
        interval = self.config.min_page_interval_s
        if interval <= 0 or self._last_source_call_at is None:
            self._last_source_call_at = self._clock()
            return
        wait = self._last_source_call_at + interval - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._last_source_call_at = self._clock()

    def due(self, group_key: str, *,
            at: float | None = None) -> bool:
        """Upkeep-lane check: active consent, flood gate clear,
        per-group interval elapsed since last enumeration."""
        now = self._clock() if at is None else float(at)
        if self.store.active_consent(group_key, at=now) is None:
            return False
        if self.store.flood_until() > now:
            return False
        last = self.store.sync_state(group_key)[
            "last_enumeration_at"]
        return last is None or now - float(last) \
            >= self.config.min_sync_interval_s

    # -- presence -----------------------------------------------------

    def verify_presence(self, group_key: str
                        ) -> dict[str, Any]:
        """Explicit presence/admin check for a status command.
        Consent first: a non-consenting group is not probed."""
        now = self._clock()
        consent = self.store.active_consent(group_key, at=now)
        if consent is None:
            return {"group_key": group_key, "verified": False,
                    "outcome": self._consent_outcome(group_key, now),
                    "note": "no active owner consent — the group "
                            "is not probed"}
        if self.store.flood_until() > now:
            return {"group_key": group_key, "verified": False,
                    "outcome": "flood_wait",
                    "retry_at": self.store.flood_until()}
        try:
            presence = self._presence(group_key)
        except FloodWaitError as exc:
            until = self.store.set_flood_until(now + exc.seconds)
            return {"group_key": group_key, "verified": False,
                    "outcome": "flood_wait", "retry_at": until}
        except Exception as exc:  # noqa: BLE001 - labelled
            return {"group_key": group_key, "verified": False,
                    "outcome": "error", "error": str(exc)}
        verdict = self._presence_verdict(consent, presence)
        return {"group_key": group_key,
                "verified": verdict is None,
                "outcome": verdict or "verified",
                "present": presence.present,
                "is_admin": presence.is_admin
                or presence.is_creator}

    def _presence(self, group_key: str) -> CompanionPresence:
        self._pace()
        return CompanionPresence.coerce(
            self._source.companion_status(group_key))

    @staticmethod
    def _presence_verdict(consent: ConsentRecord,
                          presence: CompanionPresence
                          ) -> str | None:
        if presence.is_bot:
            return "companion_is_bot"
        if not presence.present:
            return "companion_absent"
        if presence.user_id and \
                presence.user_id != consent.companion_user_id:
            return "companion_mismatch"
        if not (presence.is_admin or presence.is_creator):
            return "companion_not_admin"
        return None

    _REMEDIES = {
        "companion_absent":
            "the group's owner can invite Devon's companion "
            "account into the group and promote it to admin; "
            "bot-only coverage continues meanwhile",
        "companion_not_admin":
            "the group's owner/admins can promote Devon's "
            "companion account to admin; bot-only coverage "
            "continues meanwhile",
        "companion_mismatch":
            "the account present is not the companion the owner "
            "consented to — the owner can re-grant consent for "
            "the correct companion account",
        "companion_is_bot":
            "the consented account is a bot; companion sync "
            "needs Devon's own user account, invited and "
            "promoted by the group's owner",
    }

    def _consent_outcome(self, group_key: str, now: float) -> str:
        record = self.store.consent(group_key)
        if record is None:
            return "no_consent"
        state = record.state(now)
        return {"revoked": "consent_revoked",
                "expired": "consent_expired"}.get(state,
                                                  "no_consent")

    # -- the sync -----------------------------------------------------

    def sync_group(self, group_key: str, *,
                   force: bool = False,
                   defer_identity: bool = False) -> SyncResult:
        """One paced, consent-gated enumeration attempt.

        ``force`` skips only the per-group interval (an owner
        pressing "sync now"); it never skips consent, presence,
        pacing or the flood gate.  ``defer_identity`` leaves
        the identity ledger untouched — the router records
        identity once, for the CHOSEN route only (R56-12)."""
        with self._lock:
            return self._sync_group(
                str(group_key), force=force,
                defer_identity=defer_identity)

    def _refuse(self, group: str, outcome: str, now: float, *,
                limitation: str = "", error: str = "",
                remedy: str = "",
                retry_at: float | None = None) -> SyncResult:
        self.store.record_sync(group, outcome=outcome, at=now)
        return SyncResult(
            group_key=group, outcome=outcome, at=now,
            limitation=limitation or BOT_ONLY_LIMITATION,
            error=error, remedy=remedy, retry_at=retry_at)

    def _sync_group(self, group: str, *,
                    force: bool,
                    defer_identity: bool = False) -> SyncResult:
        now = self._clock()
        consent = self.store.active_consent(group, at=now)
        if consent is None:
            # No consent => no source call of any kind.  The
            # group is not probed, listed or scraped.
            outcome = self._consent_outcome(group, now)
            return self._refuse(
                group, outcome, now,
                remedy="the group's owner can opt in by inviting "
                       "Devon's companion account, promoting it "
                       "to admin and granting consent; bot-only "
                       "coverage continues meanwhile")
        flood_until = self.store.flood_until()
        if flood_until > now:
            return self._refuse(
                group, "flood_wait", now, retry_at=flood_until,
                error="companion account is in a platform "
                      "flood-wait; honouring it in full")
        if not force:
            last = self.store.sync_state(group)[
                "last_enumeration_at"]
            if last is not None and now - float(last) \
                    < self.config.min_sync_interval_s:
                return self._refuse(
                    group, "rate_limited", now,
                    retry_at=float(last)
                    + self.config.min_sync_interval_s,
                    error="per-group sync interval has not "
                          "elapsed; respecting the limit")
        # Presence/admin verification before any enumeration.
        try:
            presence = self._presence(group)
        except FloodWaitError as exc:
            until = self.store.set_flood_until(
                self._clock() + exc.seconds)
            return self._refuse(
                group, "flood_wait", self._clock(),
                retry_at=until,
                error="platform flood-wait on presence check; "
                      "honouring it in full")
        except Exception as exc:  # noqa: BLE001 - labelled
            return self._refuse(group, "error", self._clock(),
                                error=f"presence check failed: "
                                      f"{exc}")
        verdict = self._presence_verdict(consent, presence)
        if verdict is not None:
            return self._refuse(
                group, verdict, self._clock(),
                remedy=self._REMEDIES.get(verdict, ""))
        return self._enumerate(group, consent,
                               defer_identity=defer_identity)

    def _enumerate(self, group: str,
                   consent: ConsentRecord, *,
                   defer_identity: bool = False) -> SyncResult:
        cfg = self.config
        include_seen = "last_seen_class" in consent.scope
        rows: dict[str, dict[str, Any]] = {}
        admin_ids: set[str] = set()
        owner_ids: set[str] = set()
        roster_total: int | None = None
        cursor: Any = None
        seen_cursors: set[str] = set()
        pages = skipped = dropped = 0
        flood_honoured = 0.0
        truncated = False
        while True:
            # Consent is re-checked before every page: revocation
            # mid-sync stops the enumeration and discards rows.
            if self.store.active_consent(
                    group, at=self._clock()) is None:
                result = self._refuse(
                    group, "aborted_consent_revoked",
                    self._clock(),
                    error="consent was revoked/expired "
                          "mid-sync; fetched rows discarded")
                result.pages = pages
                return result
            if pages >= cfg.max_pages_per_sync:
                truncated = True
                break
            page, failure = self._fetch_page(group, cursor)
            if failure is not None:
                failure.pages = pages
                failure.flood_waits_honoured_s = flood_honoured
                return failure
            assert page is not None
            flood_honoured += page[1]
            page = page[0]
            pages += 1
            if page.roster_total is not None:
                roster_total = page.roster_total
            for raw in page.rows:
                row, drop = sanitize_participant(
                    raw, now=self._clock(),
                    include_last_seen=include_seen)
                dropped += drop
                if row is None:
                    skipped += 1
                    continue
                rows[row["user_id"]] = row
                if row["role"] == "owner":
                    owner_ids.add(row["user_id"])
                    admin_ids.add(row["user_id"])
                elif row["role"] == "admin":
                    admin_ids.add(row["user_id"])
            if len(rows) >= cfg.max_rows_per_sync:
                truncated = page.next_cursor is not None \
                    or len(rows) > cfg.max_rows_per_sync
                if len(rows) > cfg.max_rows_per_sync:
                    keep = list(rows)[:cfg.max_rows_per_sync]
                    rows = {k: rows[k] for k in keep}
                    admin_ids &= set(rows)
                    owner_ids &= set(rows)
                break
            if page.next_cursor is None:
                break
            marker = repr(page.next_cursor)
            if marker in seen_cursors:
                # A looping cursor must not become a scrape loop.
                truncated = True
                break
            seen_cursors.add(marker)
            cursor = page.next_cursor
        now = self._clock()
        complete = not truncated
        limitation = (
            "last-seen is the privacy-exposed status class "
            "only; members who hide it read unknown"
            if include_seen else
            "owner granted roster scope only — no last-seen "
            "classes synced")
        if truncated:
            limitation = (
                "companion enumeration hit the per-sync cap — "
                "members past it are unknown; " + limitation)
        if roster_total is not None and complete \
                and roster_total > len(rows):
            complete = False
            limitation = (
                "platform roster total exceeds the enumerated "
                "rows — the difference is unknown; " + limitation)
        if roster_total is None and complete:
            roster_total = len(rows)
        elif roster_total is not None:
            roster_total = max(roster_total, len(rows))
        outcome = "synced" if complete else "truncated"
        self.store.record_sync(group, outcome=outcome, at=now,
                               enumerated=True,
                               row_count=len(rows),
                               complete=complete)
        ledger = self.identity.record_roster(
            group, list(rows.values()), complete=complete, at=now) \
            if self.identity is not None \
            and not defer_identity else {
                "changes": [], "announcements": []}
        return SyncResult(
            group_key=group, outcome=outcome,
            rows=list(rows.values()), complete=complete,
            truncated=truncated, roster_total=roster_total,
            admin_ids=admin_ids, owner_ids=owner_ids,
            limitation=limitation, pages=pages,
            skipped_rows=skipped,
            dropped_sensitive_fields=dropped,
            flood_waits_honoured_s=flood_honoured, at=now,
            changes=ledger["changes"],
            announcements=ledger["announcements"])

    def _fetch_page(self, group: str, cursor: Any
                    ) -> tuple[tuple[ParticipantPage, float] | None,
                               SyncResult | None]:
        """One page with flood-wait honour + bounded backoff.
        Returns ``((page, flood_seconds_slept), None)`` or
        ``(None, refusal)`` — partial rows are the caller's to
        discard, which every refusal path does."""
        cfg = self.config
        flood_retries = transient_retries = 0
        honoured = 0.0
        while True:
            try:
                self._pace()
                raw = self._source.fetch_participants(
                    group, cursor=cursor, limit=cfg.page_size)
                return (ParticipantPage.coerce(raw), honoured), None
            except FloodWaitError as exc:
                until = self.store.set_flood_until(
                    self._clock() + exc.seconds)
                if exc.seconds <= cfg.flood_wait_sleep_cap_s \
                        and flood_retries < cfg.max_flood_retries:
                    # Wait the platform's full sentence, then
                    # retry the same cursor — never early.
                    self._sleep(exc.seconds)
                    honoured += exc.seconds
                    flood_retries += 1
                    continue
                return None, self._refuse(
                    group, "flood_wait", self._clock(),
                    retry_at=until,
                    error="platform flood-wait; sync deferred "
                          "rather than retried early, partial "
                          "rows discarded")
            except CompanionSourceError as exc:
                if transient_retries < cfg.max_transient_retries:
                    delay = min(
                        cfg.backoff_cap_s,
                        cfg.backoff_base_s
                        * (2 ** transient_retries))
                    self._sleep(delay)
                    transient_retries += 1
                    continue
                return None, self._refuse(
                    group, "error", self._clock(),
                    error=f"participant fetch failed after "
                          f"backoff: {exc}")
            except Exception as exc:  # noqa: BLE001 - labelled
                return None, self._refuse(
                    group, "error", self._clock(),
                    error=f"participant fetch failed: {exc}")

    # -- registry feeding + coverage -----------------------------------

    def sync_into_registry(self, registry: Any, group_key: str, *,
                           platform: str = "telegram",
                           force: bool = False) -> dict[str, Any]:
        """Sync one group and, only on a real enumeration, fold
        it into the member registry.  Every refusal/deferral
        leaves the registry — and therefore bot-only coverage —
        exactly as it was."""
        result = self.sync_group(group_key, force=force)
        out: dict[str, Any] = {"sync": result.to_dict()}
        if result.available:
            out["reconcile"] = registry.reconcile_roster(
                group_key, result.roster_fetch(),
                platform=platform, at=result.at)
        out["coverage"] = self.coverage_report(
            group_key, registry=registry)
        return out

    def sync_consented_groups(self, registry: Any = None, *,
                              platform: str = "telegram"
                              ) -> dict[str, Any]:
        """Upkeep sweep over **consented groups only** — the
        consent store is the itinerary, never the companion
        account's dialog list.  Non-consenting groups are not
        touched, probed or enumerated."""
        results: dict[str, Any] = {}
        for group in self.store.consented_groups(
                at=self._clock()):
            if registry is not None:
                results[group] = self.sync_into_registry(
                    registry, group, platform=platform)
            else:
                results[group] = self.sync_group(group).to_dict()
        return {"groups": results,
                "consented_group_count": len(results)}

    def coverage_report(self, group_key: str, *,
                        registry: Any = None,
                        known: int | None = None,
                        roster_total: int | None = None
                        ) -> dict[str, Any]:
        """Coverage honesty for one tenant, either mode.

        Companion mode (active consent + a completed
        enumeration on record): known of roster total, unknown
        count real.  Bot-only mode: the registry's own coverage
        fields pass through **unchanged**, annotated with the
        mode, the inactive basis ("last seen by the bot since
        she was added") and the named limitation; the unknown
        count stays ``None`` labelled unknown unless the
        platform gave a member count — never dressed as ``0``."""
        now = self._clock()
        group = str(group_key)
        consent = self.store.consent(group)
        state = self.store.sync_state(group)
        companion_active = consent is not None \
            and consent.state(now) == "active"
        # A later refusal (rate-limited, flood) records an
        # attempt but must not un-know an enumeration on record.
        enumerated = state["last_enumeration_at"] is not None
        mode = "companion" if companion_active and enumerated \
            else "bot_only"
        if registry is not None:
            cov = dict(registry.coverage(group))
        else:
            known_n = int(known or 0)
            if roster_total is not None:
                unknown: int | None = max(
                    0, int(roster_total) - known_n)
                label = (f"{unknown} member(s) on the roster "
                         "are not registered" if unknown else
                         "every roster member is registered")
            else:
                unknown = None
                label = ("unknown — the Bot API gives no member "
                         "list on this surface")
            cov = {"group_key": group, "known": known_n,
                   "roster_total": roster_total,
                   "roster_total_unknown": roster_total is None,
                   "unknown_count": unknown,
                   "unknown_label": label,
                   "complete": unknown == 0
                   and roster_total is not None,
                   "coverage": "complete" if unknown == 0
                   and roster_total is not None else "incomplete",
                   "source": "", "note": "",
                   "last_reconcile_at": None}
        cov.update({
            "mode": mode,
            "companion_consent": (consent.state(now)
                                  if consent else "absent"),
            "companion_last_sync_at":
                state["last_enumeration_at"],
            "companion_last_outcome": state["last_outcome"],
            "inactive_basis": (
                "account last-seen class where privacy exposes "
                "it, plus group activity"
                if mode == "companion" else
                "last seen by the bot since she was added — "
                "pre-existing silent members are not "
                "enumerated"),
            "limitation": (
                "last-seen is the privacy-exposed status class "
                "only; hidden reads unknown"
                if mode == "companion"
                else "companion consent is no longer active — "
                     "roster stands as of the last sync; new "
                     "silent joiners are bot-only invisible "
                     "again. " + BOT_ONLY_LIMITATION
                if enumerated else BOT_ONLY_LIMITATION),
        })
        if mode == "bot_only" and not cov.get("note"):
            cov["note"] = BotApiLimitedRosterAdapter.LIMITATION
        return cov

    def status(self, group_key: str, *,
               registry: Any = None) -> dict[str, Any]:
        """Admin-facing status without probing the platform:
        consent state, last sync, coverage.  No member ids, no
        phone, no grantor id rendered."""
        now = self._clock()
        consent = self.store.consent(str(group_key))
        return {
            "group_key": str(group_key),
            "consent": consent.state(now) if consent else "absent",
            "scope": list(consent.scope) if consent else [],
            "granted_by_role": (consent.granted_by_role
                                if consent else ""),
            "sync_state": self.store.sync_state(str(group_key)),
            "flood_until": self.store.flood_until() or None,
            "coverage": self.coverage_report(
                group_key, registry=registry),
        }


class CompanionRosterAdapter:
    """The registry's ``RosterAdapter`` protocol over the
    engine, for call sites already shaped that way.  Prefer
    :meth:`CompanionSyncEngine.sync_into_registry`: through
    this adapter an unavailable fetch reaches
    ``reconcile_with_adapter``, which records the attempt
    (registry preserves prior complete coverage, but a
    never-reconciled group gets the incomplete label — the
    same label the Bot-API adapter would give it)."""

    def __init__(self, engine: CompanionSyncEngine, *,
                 force: bool = False) -> None:
        self._engine = engine
        self._force = force

    def fetch_roster(self, group_key: str) -> RosterFetch:
        return self._engine.sync_group(
            group_key, force=self._force).roster_fetch()


def render_coverage(report: Mapping[str, Any]) -> str:
    """Group-facing coverage text.  Names the mode and the
    unknown honestly; renders no ids and no phone, ever."""
    known = report.get("known", 0)
    total = report.get("roster_total")
    unknown = report.get("unknown_count")
    if report.get("mode") in ("companion", "bot_mtproto"):
        route = ("bot MTProto roster sync (Devon admin)"
                 if report.get("mode") == "bot_mtproto" else
                 "companion account roster sync, granted by "
                 "the group owner")
        head = (f"coverage: {known} known member(s)"
                + (f" of {total} on the roster"
                   if total is not None else "")
                + f" ({route})")
    else:
        head = (f"coverage: {known} known member(s)"
                + (f" of {total} on the roster"
                   if total is not None else
                   " — roster total unknown")
                + " (bot-only)")
    lines = [head]
    if unknown is None:
        lines.append("unknown members: unknown — "
                     + str(report.get("unknown_label")
                           or "not enumerable on this surface"))
    elif unknown:
        lines.append(f"unknown members: {unknown} on the "
                     "roster are not registered")
    else:
        lines.append("unknown members: none — every roster "
                     "member is registered")
    lines.append("inactive means: "
                 + str(report.get("inactive_basis") or ""))
    if report.get("limitation"):
        lines.append(str(report["limitation"]))
    return "\n".join(lines)


# -- group policy + user opt-outs -----------------------------------
#
# Roster sync on the bot route needs no opt-in beyond the bot
# being admin (the group's own admins promoted her; they can
# switch it off).  Identity history and announcements are the
# identity-ledger layer and are opt-in per group, opt-out per user.

_POLICY_SCHEMA = """
CREATE TABLE IF NOT EXISTS group_policies (
    group_key TEXT PRIMARY KEY,
    roster_sync_enabled INTEGER NOT NULL DEFAULT 1,
    identity_history_enabled INTEGER NOT NULL DEFAULT 0,
    announce_name_changes INTEGER NOT NULL DEFAULT 0,
    announce_roster_changes INTEGER NOT NULL DEFAULT 0,
    announce_status_changes INTEGER NOT NULL DEFAULT 0,
    updated_by TEXT NOT NULL DEFAULT '',
    updated_by_role TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS user_optouts (
    group_key TEXT NOT NULL,
    user_id TEXT NOT NULL,
    scope TEXT NOT NULL,
    at REAL NOT NULL,
    PRIMARY KEY (group_key, user_id, scope));
"""

#: Opt-out scopes a user can claim.  ``all`` covers both.
OPTOUT_SCOPES = ("identity_history", "name_announce", "all")


@dataclass
class GroupSyncPolicy:
    group_key: str
    roster_sync_enabled: bool = True
    identity_history_enabled: bool = False
    announce_name_changes: bool = False
    announce_roster_changes: bool = False
    announce_status_changes: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"group_key": self.group_key,
                "roster_sync_enabled": self.roster_sync_enabled,
                "identity_history_enabled":
                    self.identity_history_enabled,
                "announce_name_changes":
                    self.announce_name_changes,
                "announce_roster_changes":
                    self.announce_roster_changes,
                "announce_status_changes":
                    self.announce_status_changes}


class GroupSyncPolicyStore:
    """Per-tenant sync policy + per-user opt-outs (sqlite, same
    store file family).  Policy is set by the group's own
    owner/admins; opt-outs by the user themselves (any group,
    or globally) or a group admin for that group."""

    def __init__(self, data_dir: str | Path | None = None, *,
                 path: str | Path | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._path = Path(path).expanduser() if path is not None \
            else default_consent_path(data_dir)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self._path),
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_POLICY_SCHEMA)
        self._db.commit()

    @property
    def path(self) -> Path:
        return self._path

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def policy(self, group_key: str) -> GroupSyncPolicy:
        group = str(group_key)
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM group_policies WHERE group_key=?",
                (group,)).fetchone()
        if row is None:
            return GroupSyncPolicy(group_key=group)
        return GroupSyncPolicy(
            group_key=group,
            roster_sync_enabled=bool(row["roster_sync_enabled"]),
            identity_history_enabled=bool(
                row["identity_history_enabled"]),
            announce_name_changes=bool(
                row["announce_name_changes"]),
            announce_roster_changes=bool(
                row["announce_roster_changes"]),
            announce_status_changes=bool(
                row["announce_status_changes"]))

    def set_policy(self, group_key: str, *, actor: str,
                   actor_role: str,
                   at: float | None = None,
                   **changes: bool) -> GroupSyncPolicy:
        """Owner/admin-only policy change for *their* group."""
        role = str(actor_role or "").strip().lower()
        if role not in ("owner", "creator", "admin",
                        "administrator"):
            raise ConsentError(
                "only the group's own owner/admins can set its "
                "sync policy")
        now = self._clock() if at is None else float(at)
        current = self.policy(group_key)
        for key, value in changes.items():
            if key not in ("roster_sync_enabled",
                           "identity_history_enabled",
                           "announce_name_changes",
                           "announce_roster_changes",
                           "announce_status_changes"):
                raise ConsentError(f"unknown policy field {key!r}")
            setattr(current, key, bool(value))
        if (current.announce_name_changes
                or current.announce_status_changes) \
                and not current.identity_history_enabled:
            raise ConsentError(
                "announcing identity changes requires identity "
                "history enabled for the group first")
        with self._lock:
            self._db.execute(
                "INSERT INTO group_policies (group_key,"
                " roster_sync_enabled, identity_history_enabled,"
                " announce_name_changes, announce_roster_changes,"
                " announce_status_changes, updated_by,"
                " updated_by_role, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(group_key) DO UPDATE SET"
                " roster_sync_enabled=excluded.roster_sync_enabled,"
                " identity_history_enabled="
                "  excluded.identity_history_enabled,"
                " announce_name_changes="
                "  excluded.announce_name_changes,"
                " announce_roster_changes="
                "  excluded.announce_roster_changes,"
                " announce_status_changes="
                "  excluded.announce_status_changes,"
                " updated_by=excluded.updated_by,"
                " updated_by_role=excluded.updated_by_role,"
                " updated_at=excluded.updated_at",
                (current.group_key,
                 int(current.roster_sync_enabled),
                 int(current.identity_history_enabled),
                 int(current.announce_name_changes),
                 int(current.announce_roster_changes),
                 int(current.announce_status_changes),
                 str(actor or ""),
                 "owner" if role in ("owner", "creator")
                 else "admin", now))
            self._db.commit()
        return current

    def set_user_optout(self, group_key: str, user_id: str, *,
                        scope: str = "all", actor: str,
                        actor_role: str = "member",
                        opted_out: bool = True,
                        at: float | None = None) -> dict[str, Any]:
        """A user's opt-out, per group or global (``group_key``
        ``"*"``, self only).  Self-service always; a group
        admin may record one for their group (e.g. relaying a
        request).  Nobody can opt another user out globally."""
        group, user = str(group_key), str(user_id)
        scope = str(scope or "all").strip().lower()
        if scope not in OPTOUT_SCOPES:
            raise ConsentError(f"unknown opt-out scope {scope!r}")
        role = str(actor_role or "").strip().lower()
        is_self = str(actor) == user
        if group == "*" and not is_self:
            raise ConsentError(
                "a global identity opt-out is self-service only")
        if not is_self and role not in ("owner", "creator",
                                        "admin", "administrator"):
            raise ConsentError(
                "only the user themselves or the group's "
                "owner/admins can record an opt-out")
        now = self._clock() if at is None else float(at)
        with self._lock:
            if opted_out:
                self._db.execute(
                    "INSERT INTO user_optouts (group_key, user_id,"
                    " scope, at) VALUES (?,?,?,?)"
                    " ON CONFLICT(group_key, user_id, scope)"
                    " DO UPDATE SET at=excluded.at",
                    (group, user, scope, now))
            else:
                self._db.execute(
                    "DELETE FROM user_optouts WHERE group_key=?"
                    " AND user_id=? AND scope=?",
                    (group, user, scope))
            self._db.commit()
        return {"group_key": group, "user_id": user,
                "scope": scope, "opted_out": opted_out}

    def is_opted_out(self, group_key: str, user_id: str,
                     scope: str) -> bool:
        """Per-group or global opt-out covering ``scope``."""
        with self._lock:
            row = self._db.execute(
                "SELECT 1 FROM user_optouts WHERE user_id=?"
                " AND group_key IN (?, '*')"
                " AND scope IN (?, 'all') LIMIT 1",
                (str(user_id), str(group_key), scope)).fetchone()
        return row is not None


# -- global identity ledger (the identity-ledger layer) ---------------------

_IDENTITY_SCHEMA = """
CREATE TABLE IF NOT EXISTS identity_current (
    user_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    status_class TEXT NOT NULL DEFAULT '',
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS identity_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    old_value TEXT NOT NULL DEFAULT '',
    new_value TEXT NOT NULL DEFAULT '',
    observed_in_group TEXT NOT NULL DEFAULT '',
    at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_identity_events_user
    ON identity_events(user_id, at);
CREATE TABLE IF NOT EXISTS identity_memberships (
    group_key TEXT NOT NULL,
    user_id TEXT NOT NULL,
    present INTEGER NOT NULL DEFAULT 1,
    role TEXT NOT NULL DEFAULT 'member',
    first_seen_at REAL NOT NULL,
    last_seen_at REAL NOT NULL,
    PRIMARY KEY (group_key, user_id));
CREATE INDEX IF NOT EXISTS idx_identity_memberships_user
    ON identity_memberships(user_id, present);
CREATE TABLE IF NOT EXISTS identity_event_groups (
    event_id INTEGER NOT NULL,
    group_key TEXT NOT NULL,
    PRIMARY KEY (event_id, group_key));
CREATE TABLE IF NOT EXISTS identity_group_current (
    group_key TEXT NOT NULL,
    user_id TEXT NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    status_class TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL,
    PRIMARY KEY (group_key, user_id));
"""


def _announce_text(kind: str, old: str, new: str,
                   current_name: str = "") -> str:
    # Phone-shaped names never announce (R56-10).
    old = redact_phone_shaped(old)
    new = redact_phone_shaped(new)
    current_name = redact_phone_shaped(current_name)
    if kind == "name_change":
        return f"Name change: {old or '(none)'} → {new or '(none)'}"
    if kind == "username_change":
        label = current_name or "A member"
        return (f"{label} changed username: "
                f"@{old or '(none)'} → @{new or '(none)'}")
    if kind == "join":
        return f"{new or 'A member'} joined the group"
    if kind == "leave":
        return f"{old or 'A member'} left the group"
    if kind == "admin_change":
        return (f"{current_name or 'A member'} is now "
                f"{new} (was {old})")
    return f"Identity update: {old} → {new}"


def _announcement(group_key: str, kind: str, text: str, *,
                  user_id: str = "", old: str = "",
                  new: str = "", at: float = 0.0
                  ) -> dict[str, Any]:
    """One ready-to-deliver announcement with a stable event
    identity (wave 56, R56-11): the same event redelivered
    carries the same id (outbox dedupes), a distinct later
    event — another Sam joining next week — carries a
    different one and delivers.  ``at`` rides along so the
    outbox never has to guess identity from text alone."""
    ident = hashlib.sha256("\x00".join([
        str(group_key), str(kind), str(user_id),
        str(old), str(new), repr(float(at)),
    ]).encode()).hexdigest()
    return {"id": ident, "group_key": str(group_key),
            "kind": str(kind),
            "text": scrub_phone_text(text),
            "user_id": str(user_id), "at": float(at)}


class IdentityLedger:
    """Global identity history with per-group privacy gates.

    One current record + append-only change events per user
    (name / username / status class), and a membership snapshot
    per group that defines **common groups**.  A change is
    recorded only if the user shares at least one group that
    enabled identity history and where they have not opted out;
    it is announced only into common groups that enabled
    announcements and where they have not opted out.  Status
    changes are logged, announced only if a group explicitly
    enabled that (spam by default is a bug).  First observation
    is a baseline, never announced as a change."""

    def __init__(self, policy_store: GroupSyncPolicyStore, *,
                 path: str | Path | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._policies = policy_store
        self._path = Path(path).expanduser() if path is not None \
            else policy_store.path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self._path),
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_IDENTITY_SCHEMA)
        self._db.commit()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- membership snapshot / common groups ------------------------

    def common_groups(self, user_id: str) -> list[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT group_key FROM identity_memberships"
                " WHERE user_id=? AND present=1"
                " ORDER BY group_key", (str(user_id),)).fetchall()
        return [str(r["group_key"]) for r in rows]

    def _eligible_groups(self, user_id: str, *,
                         announce_kind: str | None = None
                         ) -> list[str]:
        """Common groups where history may be recorded (and,
        with ``announce_kind``, where it may be announced)."""
        out = []
        for group in self.common_groups(user_id):
            policy = self._policies.policy(group)
            if not policy.identity_history_enabled:
                continue
            if self._policies.is_opted_out(
                    group, user_id, "identity_history"):
                continue
            if announce_kind in ("name_change",
                                 "username_change"):
                if not policy.announce_name_changes:
                    continue
                if self._policies.is_opted_out(
                        group, user_id, "name_announce"):
                    continue
            elif announce_kind == "status_change":
                if not policy.announce_status_changes:
                    continue
            out.append(group)
        return out

    def record_roster(self, group_key: str,
                      rows: Iterable[Mapping[str, Any]], *,
                      complete: bool,
                      at: float | None = None) -> dict[str, Any]:
        """Fold one enumeration into the membership snapshot +
        identity ledger.  Returns roster-diff changes (join /
        leave / admin change; leaves only from a complete
        enumeration) and ready announcements.  The first
        enumeration of a group is a baseline: pre-existing
        members are discovered, not announced as joining."""
        now = self._clock() if at is None else float(at)
        group = str(group_key)
        rows = [r for r in rows if r.get("user_id")]
        changes: list[dict[str, Any]] = []
        announcements: list[dict[str, Any]] = []
        with self._lock:
            prior_rows = self._db.execute(
                "SELECT user_id, present, role FROM"
                " identity_memberships WHERE group_key=?",
                (group,)).fetchall()
            baseline = not prior_rows
            prior = {str(r["user_id"]): r for r in prior_rows}
            seen: set[str] = set()
            for row in rows:
                uid = str(row["user_id"])
                seen.add(uid)
                role = str(row.get("role") or "member")
                old = prior.get(uid)
                if old is None or not old["present"]:
                    if not baseline:
                        changes.append({
                            "kind": "join", "user_id": uid,
                            "group_key": group,
                            "old_value": "",
                            "new_value": redact_phone_shaped(
                                row.get("name")),
                            "at": now})
                elif str(old["role"]) != role:
                    changes.append({
                        "kind": "admin_change", "user_id": uid,
                        "group_key": group,
                        "old_value": str(old["role"]),
                        "new_value": role, "at": now})
                self._db.execute(
                    "INSERT INTO identity_memberships (group_key,"
                    " user_id, present, role, first_seen_at,"
                    " last_seen_at) VALUES (?,?,1,?,?,?)"
                    " ON CONFLICT(group_key, user_id) DO UPDATE"
                    " SET present=1, role=excluded.role,"
                    " last_seen_at=excluded.last_seen_at",
                    (group, uid, role, now, now))
            if complete and not baseline:
                for uid, old in prior.items():
                    if old["present"] and uid not in seen:
                        changes.append({
                            "kind": "leave", "user_id": uid,
                            "group_key": group,
                            "old_value": self._current_name(uid),
                            "new_value": "", "at": now})
                        self._db.execute(
                            "UPDATE identity_memberships"
                            " SET present=0, last_seen_at=?"
                            " WHERE group_key=? AND user_id=?",
                            (now, group, uid))
            self._db.commit()
        # Identity observations after membership lands, so the
        # synced group counts as a common group for gating.
        for row in rows:
            observed = self.observe_identity(
                str(row["user_id"]),
                display_name=str(row.get("name") or ""),
                username=str(row.get("username") or ""),
                status_class=str(
                    row.get("account_last_seen_class") or ""),
                observed_in_group=group, at=now)
            changes.extend(observed["changes"])
            announcements.extend(observed["announcements"])
        policy = self._policies.policy(group)
        if policy.announce_roster_changes and not baseline:
            for change in changes:
                if change["kind"] in ("join", "leave",
                                      "admin_change") \
                        and not self._policies.is_opted_out(
                            group, change["user_id"],
                            "name_announce"):
                    announcements.append(_announcement(
                        group, change["kind"],
                        _announce_text(
                            change["kind"],
                            change["old_value"],
                            change["new_value"],
                            self._current_name(
                                change["user_id"])),
                        user_id=change["user_id"],
                        old=change["old_value"],
                        new=change["new_value"], at=now))
        return {"baseline": baseline, "changes": changes,
                "announcements": announcements}

    def _current_name(self, user_id: str) -> str:
        with self._lock:
            row = self._db.execute(
                "SELECT display_name FROM identity_current"
                " WHERE user_id=?", (str(user_id),)).fetchone()
        return str(row["display_name"]) if row else ""

    # -- identity observation ----------------------------------------

    def observe_identity(self, user_id: str, *,
                         display_name: str | None = None,
                         username: str | None = None,
                         status_class: str | None = None,
                         observed_in_group: str = "",
                         at: float | None = None
                         ) -> dict[str, Any]:
        """Record one observation; detect + log changes; build
        announcements for eligible common groups.  Skipped
        (nothing stored) when no common group enabled history
        for this user, or the user opted out everywhere."""
        now = self._clock() if at is None else float(at)
        uid = str(user_id)
        if not uid:
            return {"recorded": False, "reason": "no user id",
                    "changes": [], "announcements": []}
        if display_name is not None:
            display_name = redact_phone_shaped(display_name)
        if username is not None:
            username = redact_phone_shaped(
                str(username).lstrip("@"))
        source_group = str(observed_in_group or "")
        # Opt-out is per observation SOURCE too (R56-4b): a
        # change observed in a group where the user opted out
        # is not recorded at all — it does not leak into
        # another eligible group's history/announcements.
        if source_group and self._policies.is_opted_out(
                source_group, uid, "identity_history"):
            return {"recorded": False,
                    "reason": "user opted out of identity "
                              "history in the observed group",
                    "changes": [], "announcements": []}
        eligible = self._eligible_groups(uid)
        if not eligible:
            return {"recorded": False,
                    "reason": "no common group enabled identity "
                              "history for this user (or user "
                              "opted out)",
                    "changes": [], "announcements": []}
        # Visibility is frozen at record time (R56-4a): the
        # groups eligible NOW may see this event later; a
        # group enabling history afterwards does not inherit
        # events observed only in other tenants.
        visible_groups = list(eligible)
        changes: list[dict[str, Any]] = []
        announcements: list[dict[str, Any]] = []
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM identity_current WHERE user_id=?",
                (uid,)).fetchone()
            if row is None:
                self._db.execute(
                    "INSERT INTO identity_current (user_id,"
                    " display_name, username, status_class,"
                    " first_seen_at, last_seen_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (uid, display_name or "", username or "",
                     status_class or "", now, now, now))
                self._snapshot_groups(
                    visible_groups, uid,
                    {"display_name": display_name or "",
                     "username": username or "",
                     "status_class": status_class or ""}, now)
                self._db.commit()
                return {"recorded": True, "baseline": True,
                        "changes": [], "announcements": []}
            current = {"display_name": row["display_name"] or "",
                       "username": row["username"] or "",
                       "status_class": row["status_class"] or ""}
            incoming = {"display_name": display_name,
                        "username": username,
                        "status_class": status_class}
            kinds = {"display_name": "name_change",
                     "username": "username_change",
                     "status_class": "status_change"}
            for field_name, kind in kinds.items():
                new = incoming[field_name]
                if new is None or new == current[field_name]:
                    continue
                if field_name == "status_class" and not new:
                    continue  # hidden now != a change to log
                if field_name == "display_name" and not new:
                    continue  # a roster row without a name
                # Username removal IS a change (wave 56): the
                # stale username does not persist forever.
                if not current[field_name]:
                    current[field_name] = new  # fill baseline
                    continue
                change = {"kind": kind, "user_id": uid,
                          "old_value": current[field_name],
                          "new_value": new, "at": now}
                changes.append(change)
                cursor = self._db.execute(
                    "INSERT INTO identity_events (user_id, kind,"
                    " old_value, new_value, observed_in_group,"
                    " at) VALUES (?,?,?,?,?,?)",
                    (uid, kind, current[field_name], new,
                     source_group, now))
                for visible in visible_groups:
                    self._db.execute(
                        "INSERT OR IGNORE INTO"
                        " identity_event_groups (event_id,"
                        " group_key) VALUES (?,?)",
                        (cursor.lastrowid, visible))
                current[field_name] = new
            self._db.execute(
                "UPDATE identity_current SET display_name=?,"
                " username=?, status_class=?, last_seen_at=?,"
                " updated_at=? WHERE user_id=?",
                (current["display_name"], current["username"],
                 current["status_class"], now, now, uid))
            self._snapshot_groups(visible_groups, uid, current,
                                  now)
            self._db.commit()
        for change in changes:
            for group in self._eligible_groups(
                    uid, announce_kind=change["kind"]):
                announcements.append(_announcement(
                    group, change["kind"],
                    _announce_text(
                        change["kind"], change["old_value"],
                        change["new_value"],
                        current["display_name"]),
                    user_id=uid, old=change["old_value"],
                    new=change["new_value"], at=now))
        return {"recorded": True, "baseline": False,
                "changes": changes,
                "announcements": announcements}

    def _snapshot_groups(self, groups: list[str], uid: str,
                         current: Mapping[str, str],
                         now: float) -> None:
        """Per-tenant current-identity snapshot.  Caller holds
        the lock; no commit.  ``history_for`` serves THIS
        group's snapshot, never the global current record a
        name seen only elsewhere could leak through."""
        for group in groups:
            self._db.execute(
                "INSERT INTO identity_group_current (group_key,"
                " user_id, display_name, username, status_class,"
                " updated_at) VALUES (?,?,?,?,?,?)"
                " ON CONFLICT(group_key, user_id) DO UPDATE SET"
                " display_name=excluded.display_name,"
                " username=excluded.username,"
                " status_class=excluded.status_class,"
                " updated_at=excluded.updated_at",
                (group, uid, current.get("display_name", ""),
                 current.get("username", ""),
                 current.get("status_class", ""), now))

    def observe_peer_update(self, update: Any, *,
                            at: float | None = None
                            ) -> dict[str, Any]:
        """One MTProto peer update (``updateUserName`` /
        ``updateUserStatus``, dict or client object).  Unknown
        update kinds are labelled and ignored, never guessed."""
        now = self._clock() if at is None else float(at)
        kind = str(_get(update, "_", "type", "kind")
                   or type(update).__name__)
        uid = _get(update, "user_id", "id")
        if uid in (None, ""):
            return {"recorded": False, "reason": "no user id",
                    "changes": [], "announcements": []}
        lowered = kind.lower()
        if "username" in lowered or "user_name" in lowered \
                or lowered.endswith("updateusername"):
            name = " ".join(filter(None, [
                str(_get(update, "first_name") or ""),
                str(_get(update, "last_name") or "")])).strip()
            username = _get(update, "username")
            if username in (None, ""):
                usernames = _get(update, "usernames") or []
                for entry in usernames:
                    candidate = _get(entry, "username") \
                        if not isinstance(entry, str) else entry
                    if candidate:
                        username = candidate
                        break
            return self.observe_identity(
                str(uid), display_name=name or None,
                username=(str(username).lstrip("@")
                          if username else None), at=now)
        if "userstatus" in lowered or "user_status" in lowered \
                or lowered.endswith("updateuserstatus"):
            status = _get(update, "status", "status_kind")
            seen_class = normalize_last_seen_class(
                status if isinstance(status, str)
                else type(status).__name__ if status else None,
                now=now,
                was_online=_get(update, "was_online")
                or (_get(status, "was_online")
                    if status is not None else None))
            return self.observe_identity(
                str(uid), status_class=seen_class or None,
                at=now)
        return {"recorded": False,
                "reason": f"unhandled peer update {kind!r}",
                "changes": [], "announcements": []}

    def history_for(self, user_id: str, *,
                    requesting_group: str) -> dict[str, Any]:
        """Identity history, gated: the requesting group must be
        a common group with history enabled and no user opt-out
        there.  Otherwise refused with the reason named — the
        global ledger is not a lookup service for strangers."""
        uid, group = str(user_id), str(requesting_group)
        if group not in self.common_groups(uid):
            return {"ok": False, "user_id": uid,
                    "reason": "not a common group — identity "
                              "history is only visible where "
                              "the user is a member"}
        if not self._policies.policy(group) \
                .identity_history_enabled:
            return {"ok": False, "user_id": uid,
                    "reason": "identity history is not enabled "
                              "in this group"}
        if self._policies.is_opted_out(group, uid,
                                       "identity_history"):
            return {"ok": False, "user_id": uid,
                    "reason": "the user opted out of identity "
                              "history in this group"}
        with self._lock:
            # Tenant-scoped events (R56-4a): only events this
            # group was eligible to see when they were
            # recorded.  Legacy rows without visibility records
            # keep the old common-group gate, scoped to their
            # observed group (peer updates: any eligible).
            events = self._db.execute(
                "SELECT e.kind, e.old_value, e.new_value, e.at"
                " FROM identity_events e WHERE e.user_id=?"
                " AND (EXISTS (SELECT 1 FROM identity_event_groups"
                "   v WHERE v.event_id=e.id AND v.group_key=?)"
                "  OR (NOT EXISTS (SELECT 1 FROM"
                "   identity_event_groups v WHERE v.event_id=e.id)"
                "   AND (e.observed_in_group=?"
                "    OR e.observed_in_group='')))"
                " ORDER BY e.id", (uid, group, group)).fetchall()
            snapshot = self._db.execute(
                "SELECT * FROM identity_group_current"
                " WHERE group_key=? AND user_id=?",
                (group, uid)).fetchone()
            current = None
            if snapshot is not None:
                current = {
                    "display_name": redact_phone_shaped(
                        snapshot["display_name"]),
                    "username": redact_phone_shaped(
                        snapshot["username"]),
                    "status_class": snapshot["status_class"],
                    "updated_at": snapshot["updated_at"]}
            elif events:
                # Legacy store: no per-group snapshot yet, but
                # this group may see these events — serve the
                # global current, redacted.
                row = self._db.execute(
                    "SELECT * FROM identity_current"
                    " WHERE user_id=?", (uid,)).fetchone()
                if row is not None:
                    current = {
                        "display_name": redact_phone_shaped(
                            row["display_name"]),
                        "username": redact_phone_shaped(
                            row["username"]),
                        "status_class": row["status_class"],
                        "first_seen_at": row["first_seen_at"],
                        "last_seen_at": row["last_seen_at"]}
        return {"ok": True, "user_id": uid,
                "current": current,
                "events": [{"kind": e["kind"],
                            "old_value": redact_phone_shaped(
                                e["old_value"]),
                            "new_value": redact_phone_shaped(
                                e["new_value"]),
                            "at": e["at"]} for e in events]}


# -- bot-token MTProto route (primary) -------------------------------

@dataclass
class BotMtprotoProvisioning:
    """Bot application credentials, referenced never held:
    ``api_id`` + vault references for the ``api_hash`` and bot
    token.  Provisioned once by whoever operates Devon's bot
    application; group owners never see or supply these."""

    api_id: int | None = None
    api_hash_secret_ref: str = ""
    bot_token_secret_ref: str = ""
    expected_bot_user_id: str = ""

    def missing(self) -> list[str]:
        out = []
        if not self.api_id or int(self.api_id) <= 0:
            out.append("api_id")
        if not str(self.api_hash_secret_ref or "").strip():
            out.append("api_hash (vault reference)")
        if not str(self.bot_token_secret_ref or "").strip():
            out.append("bot token (vault reference)")
        return out

    @property
    def ready(self) -> bool:
        return not self.missing()

    def to_dict(self) -> dict[str, Any]:
        """Provisioning status only — no credential values, no
        references rendered."""
        return {"ready": self.ready, "missing": self.missing(),
                "api_id_present": bool(self.api_id),
                "api_hash_present":
                    bool(self.api_hash_secret_ref),
                "bot_token_present":
                    bool(self.bot_token_secret_ref)}

    @classmethod
    def from_env_presence(cls, env: Mapping[str, str], *,
                          api_id_key: str = "TELEGRAM_API_ID",
                          api_hash_key: str = "TELEGRAM_API_HASH",
                          bot_token_key: str = "TELEGRAM_BOT_TOKEN"
                          ) -> "BotMtprotoProvisioning":
        """Presence check over an env mapping without retaining
        secret values: the hash/token become ``env:<KEY>``
        references for the runtime's client constructor."""
        raw_id = str(env.get(api_id_key) or "").strip()
        return cls(
            api_id=int(raw_id) if raw_id.isdigit() else None,
            api_hash_secret_ref=(
                f"env:{api_hash_key}"
                if str(env.get(api_hash_key) or "").strip()
                else ""),
            bot_token_secret_ref=(
                f"env:{bot_token_key}"
                if str(env.get(bot_token_key) or "").strip()
                else ""))


@dataclass
class BotPresence:
    """Devon's own bot standing in one group, verified now."""

    present: bool
    user_id: str = ""
    is_admin: bool = False
    is_creator: bool = False
    is_bot: bool = True
    username: str = ""
    #: Platform says the participant list is hidden/restricted
    #: for this bot in this group.
    participants_hidden: bool = False

    @classmethod
    def coerce(cls, raw: Any) -> "BotPresence":
        if isinstance(raw, cls):
            return raw
        if raw is None:
            return cls(present=False)
        role = str(_get(raw, "role", "status") or "").lower()
        explicit = _get(raw, "present", "is_member", "member")
        return cls(
            present=bool(explicit) if explicit is not None else
            role in ("member", "admin", "administrator",
                     "creator", "owner")
            or _get(raw, "user_id", "id") is not None,
            user_id=str(_get(raw, "user_id", "id") or ""),
            is_admin=bool(_get(raw, "is_admin", "admin")) or role
            in ("admin", "administrator", "creator", "owner"),
            is_creator=bool(_get(raw, "is_creator", "creator"))
            or role in ("creator", "owner"),
            is_bot=bool(_get(raw, "is_bot", "bot")
                        if _get(raw, "is_bot", "bot") is not None
                        else True),
            username=str(_get(raw, "username") or "")
            .lstrip("@"),
            participants_hidden=bool(
                _get(raw, "participants_hidden",
                     "hidden_members")))


@dataclass
class BotParticipantPage:
    """One ``channels.getParticipants`` page: rows, the
    platform ``count`` (total it claims), hidden-member flags,
    and the next offset (None = exhausted)."""

    rows: list[Any] = field(default_factory=list)
    count: int | None = None
    hidden_members: bool = False
    hidden_count: int | None = None
    next_offset: int | None = None

    @classmethod
    def coerce(cls, raw: Any, *, offset: int, limit: int
               ) -> "BotParticipantPage":
        if isinstance(raw, cls):
            page = raw
        elif isinstance(raw, Mapping):
            count = raw.get("count", raw.get("roster_total",
                                             raw.get(
                                                 "member_count")))
            page = cls(
                rows=list(raw.get("rows")
                          or raw.get("participants")
                          or raw.get("members")
                          or raw.get("users") or []),
                count=int(count) if count is not None else None,
                hidden_members=bool(raw.get("hidden_members")
                                    or raw.get(
                                        "participants_hidden")),
                hidden_count=raw.get("hidden_count"),
                next_offset=raw.get("next_offset"))
        elif isinstance(raw, (list, tuple)):
            page = cls(rows=list(raw))
        else:
            raise CompanionSourceError(
                "bot participant source returned no page")
        if page.next_offset is None and len(page.rows) >= limit:
            nxt = offset + len(page.rows)
            if page.count is None or nxt < page.count:
                page.next_offset = nxt
        return page


class BotParticipantSource(Protocol):
    """The bot-token MTProto bridge.  Two read verbs: Devon's
    own bot standing, and one ``channels.getParticipants``
    page (offset paging).  Peer updates are pushed by the
    runtime into :class:`IdentityLedger`, not pulled here."""

    def bot_status(self, group_key: str) -> Any:
        ...

    def fetch_participants_page(self, group_key: str, *,
                                offset: int = 0, limit: int = 200,
                                filter: str = "recent") -> Any:
        ...


class CallableBotParticipantSource:
    """Adapter over two plain callables — the runtime bridge
    seam (and tests)."""

    def __init__(self, status_fn: Callable[[str], Any],
                 page_fn: Callable[..., Any]) -> None:
        self._status_fn = status_fn
        self._page_fn = page_fn

    def bot_status(self, group_key: str) -> Any:
        return self._status_fn(group_key)

    def fetch_participants_page(self, group_key: str, *,
                                offset: int = 0, limit: int = 200,
                                filter: str = "recent") -> Any:
        return self._page_fn(group_key, offset=offset,
                             limit=limit, filter=filter)


_BOT_FLOOD_KEY = "flood_until_bot_mtproto"
_BOT_STATE_PREFIX = "bot_mtproto:"


class BotMtprotoSyncEngine:
    """Primary roster route: bot-token MTProto
    ``channels.getParticipants`` where Devon is admin.

    No per-group consent record and no extra account: the
    group's admins promoting Devon is the authorization, and
    they can switch roster sync off per group.  Hidden-member
    honesty, pacing, flood-wait honour and allow-listed rows
    are the same law as the companion lane.  Successful
    enumerations also feed the identity ledger (membership
    snapshot always; identity history only where opted in)."""

    def __init__(self, source: BotParticipantSource,
                 provisioning: BotMtprotoProvisioning,
                 store: ConsentStore, *,
                 policy_store: GroupSyncPolicyStore | None = None,
                 identity: IdentityLedger | None = None,
                 config: CompanionSyncConfig | None = None,
                 clock: Callable[[], float] = time.time,
                 sleeper: Callable[[float], None] = time.sleep
                 ) -> None:
        self._source = source
        self.provisioning = provisioning
        self.store = store
        self.policies = policy_store or GroupSyncPolicyStore(
            path=store.path, clock=clock)
        self.identity = identity or IdentityLedger(
            self.policies, clock=clock)
        self.config = (config or CompanionSyncConfig()).validated()
        self._clock = clock
        self._sleep = sleeper
        self._last_source_call_at: float | None = None
        self._lock = threading.RLock()

    def _pace(self) -> None:
        interval = self.config.min_page_interval_s
        if interval <= 0 or self._last_source_call_at is None:
            self._last_source_call_at = self._clock()
            return
        wait = self._last_source_call_at + interval - self._clock()
        if wait > 0:
            self._sleep(wait)
        self._last_source_call_at = self._clock()

    def _state_key(self, group: str) -> str:
        return _BOT_STATE_PREFIX + group

    def due(self, group_key: str, *,
            at: float | None = None) -> bool:
        now = self._clock() if at is None else float(at)
        if not self.provisioning.ready:
            return False
        if not self.policies.policy(group_key) \
                .roster_sync_enabled:
            return False
        if self.store.flood_until(_BOT_FLOOD_KEY) > now:
            return False
        last = self.store.sync_state(self._state_key(group_key))[
            "last_enumeration_at"]
        return last is None or now - float(last) \
            >= self.config.min_sync_interval_s

    def _refuse(self, group: str, outcome: str, now: float, *,
                limitation: str = "", error: str = "",
                remedy: str = "",
                retry_at: float | None = None) -> SyncResult:
        self.store.record_sync(self._state_key(group),
                               outcome=outcome, at=now)
        return SyncResult(
            group_key=group, outcome=outcome, at=now,
            route="bot_mtproto",
            limitation=limitation or BOT_ONLY_LIMITATION,
            error=error, remedy=remedy, retry_at=retry_at)

    def sync_group(self, group_key: str, *,
                   force: bool = False,
                   defer_identity: bool = False) -> SyncResult:
        with self._lock:
            return self._sync_group(
                str(group_key), force=force,
                defer_identity=defer_identity)

    def _sync_group(self, group: str, *,
                    force: bool,
                    defer_identity: bool = False) -> SyncResult:
        now = self._clock()
        if not self.provisioning.ready:
            return self._refuse(
                group, "not_provisioned", now,
                error="bot MTProto application credentials are "
                      "not provisioned (missing: "
                      + ", ".join(self.provisioning.missing())
                      + ")",
                remedy="whoever operates Devon's bot application "
                       "provisions api_id/api_hash + bot token "
                       "once; group owners never supply these")
        if not self.policies.policy(group).roster_sync_enabled:
            return self._refuse(
                group, "roster_sync_disabled", now,
                error="the group's admins disabled roster sync "
                      "for this group")
        flood_until = self.store.flood_until(_BOT_FLOOD_KEY)
        if flood_until > now:
            return self._refuse(
                group, "flood_wait", now, retry_at=flood_until,
                error="bot MTProto session is in a platform "
                      "flood-wait; honouring it in full")
        if not force:
            last = self.store.sync_state(self._state_key(group))[
                "last_enumeration_at"]
            if last is not None and now - float(last) \
                    < self.config.min_sync_interval_s:
                return self._refuse(
                    group, "rate_limited", now,
                    retry_at=float(last)
                    + self.config.min_sync_interval_s,
                    error="per-group sync interval has not "
                          "elapsed; respecting the limit")
        try:
            self._pace()
            presence = BotPresence.coerce(
                self._source.bot_status(group))
        except FloodWaitError as exc:
            until = self.store.set_flood_until(
                self._clock() + exc.seconds, _BOT_FLOOD_KEY)
            return self._refuse(group, "flood_wait",
                                self._clock(), retry_at=until,
                                error="platform flood-wait on "
                                      "bot status check")
        except Exception as exc:  # noqa: BLE001 - labelled
            return self._refuse(group, "error", self._clock(),
                                error=f"bot status check "
                                      f"failed: {exc}")
        if not presence.present:
            return self._refuse(
                group, "bot_absent", self._clock(),
                remedy="the group's owner/admins can add Devon "
                       "to the group and promote her to admin")
        if self.provisioning.expected_bot_user_id and \
                presence.user_id and presence.user_id != \
                self.provisioning.expected_bot_user_id:
            return self._refuse(
                group, "bot_mismatch", self._clock(),
                error="the bot present is not the provisioned "
                      "Devon bot account")
        if not (presence.is_admin or presence.is_creator):
            return self._refuse(
                group, "bot_not_admin", self._clock(),
                remedy="the group's owner/admins can promote "
                       "Devon to admin — channels."
                       "getParticipants roster sync needs the "
                       "bot admin; bot-only coverage continues "
                       "meanwhile")
        return self._enumerate(group, presence,
                               defer_identity=defer_identity)

    def _enumerate(self, group: str,
                   presence: BotPresence, *,
                   defer_identity: bool = False) -> SyncResult:
        cfg = self.config
        rows: dict[str, dict[str, Any]] = {}
        admin_ids: set[str] = set()
        owner_ids: set[str] = set()
        roster_total: int | None = None
        hidden = presence.participants_hidden
        hidden_count: int | None = None
        offset = 0
        pages = skipped = dropped = 0
        flood_honoured = 0.0
        truncated = False
        while True:
            if not self.policies.policy(group) \
                    .roster_sync_enabled:
                result = self._refuse(
                    group, "aborted_roster_sync_disabled",
                    self._clock(),
                    error="roster sync was disabled mid-sync; "
                          "fetched rows discarded")
                result.pages = pages
                return result
            if pages >= cfg.max_pages_per_sync:
                truncated = True
                break
            page, failure = self._fetch_page(group, offset)
            if failure is not None:
                failure.pages = pages
                failure.flood_waits_honoured_s = flood_honoured
                return failure
            assert page is not None
            flood_honoured += page[1]
            page = page[0]
            pages += 1
            if page.count is not None:
                roster_total = page.count
            hidden = hidden or page.hidden_members
            if page.hidden_count:
                hidden_count = page.hidden_count
            for raw in page.rows:
                row, drop = sanitize_participant(
                    raw, now=self._clock(), include_last_seen=True)
                dropped += drop
                if row is None:
                    skipped += 1
                    continue
                rows[row["user_id"]] = row
                if row["role"] == "owner":
                    owner_ids.add(row["user_id"])
                    admin_ids.add(row["user_id"])
                elif row["role"] == "admin":
                    admin_ids.add(row["user_id"])
            if len(rows) >= cfg.max_rows_per_sync:
                truncated = page.next_offset is not None \
                    or len(rows) > cfg.max_rows_per_sync
                if len(rows) > cfg.max_rows_per_sync:
                    keep = list(rows)[:cfg.max_rows_per_sync]
                    rows = {k: rows[k] for k in keep}
                    admin_ids &= set(rows)
                    owner_ids &= set(rows)
                break
            if page.next_offset is None:
                break
            if page.next_offset <= offset:
                truncated = True  # non-advancing offset: stop
                break
            offset = page.next_offset
        now = self._clock()
        complete = not truncated and not hidden
        limitation = ("last-seen is the privacy-exposed status "
                      "class only; members who hide it read "
                      "unknown")
        if hidden:
            limitation = (
                "the participant list hides some members from "
                "this bot in this group — hidden members are "
                "unknown, not absent; " + limitation)
        if truncated:
            limitation = (
                "roster enumeration hit the per-sync cap — "
                "members past it are unknown; " + limitation)
        if roster_total is not None and roster_total > len(rows):
            if complete:
                complete = False
                limitation = (
                    "channels.getParticipants count exceeds "
                    "the rows it returned — the difference is "
                    "hidden/unknown; " + limitation)
        if roster_total is None and complete:
            roster_total = len(rows)
        elif roster_total is not None:
            roster_total = max(roster_total, len(rows))
        outcome = "synced" if complete else "truncated"
        self.store.record_sync(self._state_key(group),
                               outcome=outcome, at=now,
                               enumerated=True,
                               row_count=len(rows),
                               complete=complete)
        ledger = {"changes": [], "announcements": []} \
            if defer_identity else self.identity.record_roster(
                group, list(rows.values()), complete=complete,
                at=now)
        return SyncResult(
            group_key=group, outcome=outcome,
            rows=list(rows.values()), complete=complete,
            truncated=truncated or not complete,
            roster_total=roster_total, admin_ids=admin_ids,
            owner_ids=owner_ids, limitation=limitation,
            pages=pages, skipped_rows=skipped,
            dropped_sensitive_fields=dropped,
            flood_waits_honoured_s=flood_honoured, at=now,
            route="bot_mtproto", changes=ledger["changes"],
            announcements=ledger["announcements"])

    def _fetch_page(self, group: str, offset: int
                    ) -> tuple[tuple[BotParticipantPage, float]
                               | None, SyncResult | None]:
        cfg = self.config
        flood_retries = transient_retries = 0
        honoured = 0.0
        while True:
            try:
                self._pace()
                raw = self._source.fetch_participants_page(
                    group, offset=offset, limit=cfg.page_size,
                    filter="recent")
                return (BotParticipantPage.coerce(
                    raw, offset=offset, limit=cfg.page_size),
                    honoured), None
            except FloodWaitError as exc:
                until = self.store.set_flood_until(
                    self._clock() + exc.seconds, _BOT_FLOOD_KEY)
                if exc.seconds <= cfg.flood_wait_sleep_cap_s \
                        and flood_retries < cfg.max_flood_retries:
                    self._sleep(exc.seconds)
                    honoured += exc.seconds
                    flood_retries += 1
                    continue
                return None, self._refuse(
                    group, "flood_wait", self._clock(),
                    retry_at=until,
                    error="platform flood-wait; sync deferred "
                          "rather than retried early, partial "
                          "rows discarded")
            except CompanionSourceError as exc:
                if transient_retries < cfg.max_transient_retries:
                    delay = min(cfg.backoff_cap_s,
                                cfg.backoff_base_s
                                * (2 ** transient_retries))
                    self._sleep(delay)
                    transient_retries += 1
                    continue
                return None, self._refuse(
                    group, "error", self._clock(),
                    error=f"getParticipants failed after "
                          f"backoff: {exc}")
            except Exception as exc:  # noqa: BLE001 - labelled
                return None, self._refuse(
                    group, "error", self._clock(),
                    error=f"getParticipants failed: {exc}")

    def sync_into_registry(self, registry: Any, group_key: str, *,
                           platform: str = "telegram",
                           force: bool = False) -> dict[str, Any]:
        result = self.sync_group(group_key, force=force)
        out: dict[str, Any] = {"sync": result.to_dict(),
                               "announcements":
                                   result.announcements,
                               "changes": result.changes}
        if result.available:
            out["reconcile"] = registry.reconcile_roster(
                group_key, result.roster_fetch(),
                platform=platform, at=result.at)
        out["coverage"] = self.coverage_report(
            group_key, registry=registry)
        return out

    def coverage_report(self, group_key: str, *,
                        registry: Any = None) -> dict[str, Any]:
        group = str(group_key)
        state = self.store.sync_state(self._state_key(group))
        enumerated = state["last_enumeration_at"] is not None
        if registry is not None:
            cov = dict(registry.coverage(group))
        else:
            cov = {"group_key": group, "known": 0,
                   "roster_total": None,
                   "roster_total_unknown": True,
                   "unknown_count": None,
                   "unknown_label": "unknown — no roster "
                                    "enumeration on record",
                   "complete": False, "coverage": "incomplete",
                   "source": "", "note": "",
                   "last_reconcile_at": None}
        cov.update({
            "mode": "bot_mtproto" if enumerated else "bot_only",
            "provisioning": self.provisioning.to_dict(),
            "policy": self.policies.policy(group).to_dict(),
            "bot_mtproto_last_sync_at":
                state["last_enumeration_at"],
            "bot_mtproto_last_outcome": state["last_outcome"],
            "inactive_basis": (
                "account last-seen class where privacy exposes "
                "it, plus group activity"
                if enumerated else
                "last seen by the bot since she was added — "
                "pre-existing silent members are not "
                "enumerated"),
            "limitation": (
                "last-seen is the privacy-exposed status class "
                "only; hidden members/status read unknown"
                if enumerated else BOT_ONLY_LIMITATION),
        })
        return cov


class RosterSyncRouter:
    """Route selection: bot-token MTProto first (primary public
    route), companion userbot only as fallback when the bot
    route cannot complete and the group owner consented to it,
    HTTP bot-only honesty when neither can enumerate.  Only a
    real enumeration ever reaches the registry; the better of
    two partials wins and both attempts are reported."""

    def __init__(self, bot_engine: BotMtprotoSyncEngine | None,
                 companion_engine: CompanionSyncEngine | None
                 ) -> None:
        self.bot = bot_engine
        self.companion = companion_engine
        if bot_engine is not None and companion_engine is not None \
                and companion_engine.identity is None:
            # One ledger whichever route enumerated.
            companion_engine.identity = bot_engine.identity

    def sync_group(self, group_key: str, *,
                   force: bool = False) -> dict[str, Any]:
        # Identity is recorded ONCE, for the chosen route
        # only (wave 56, R56-12): both engines defer their
        # ledger recording, so a partial bot attempt cannot
        # consume a join announcement the chosen companion
        # result then has no changes left to announce.
        attempts: list[SyncResult] = []
        chosen: SyncResult | None = None
        if self.bot is not None:
            bot_result = self.bot.sync_group(
                group_key, force=force, defer_identity=True)
            attempts.append(bot_result)
            if bot_result.available and bot_result.complete:
                chosen = bot_result
        if chosen is None and self.companion is not None:
            # Fallback only — and the companion engine itself
            # refuses without active owner consent, so this
            # probe costs a non-consenting group nothing.
            comp_result = self.companion.sync_group(
                group_key, force=force, defer_identity=True)
            attempts.append(comp_result)
            if comp_result.available and (
                    not attempts[0].available
                    or comp_result.complete
                    or len(comp_result.rows)
                    > len(attempts[0].rows)):
                chosen = comp_result
        if chosen is None and attempts and attempts[0].available:
            chosen = attempts[0]
        if chosen is not None and chosen.available:
            ledger = None
            if chosen.route == "bot_mtproto" \
                    and self.bot is not None:
                ledger = self.bot.identity
            elif self.companion is not None:
                ledger = self.companion.identity
            if ledger is None and self.bot is not None:
                ledger = self.bot.identity
            if ledger is not None:
                recorded = ledger.record_roster(
                    str(group_key), list(chosen.rows),
                    complete=chosen.complete, at=chosen.at)
                chosen.changes = recorded["changes"]
                chosen.announcements = recorded["announcements"]
        return {"group_key": str(group_key),
                "route": chosen.route if chosen else "bot_only",
                "result": chosen,
                "attempts": [a.to_dict() for a in attempts],
                "announcements": (chosen.announcements
                                  if chosen else []),
                "changes": chosen.changes if chosen else []}

    def sync_into_registry(self, registry: Any, group_key: str, *,
                           platform: str = "telegram",
                           force: bool = False) -> dict[str, Any]:
        routed = self.sync_group(group_key, force=force)
        result: SyncResult | None = routed.pop("result")
        if result is not None and result.available:
            routed["reconcile"] = registry.reconcile_roster(
                group_key, result.roster_fetch(),
                platform=platform, at=result.at)
            routed["sync"] = result.to_dict()
        routed["coverage"] = self.coverage_report(
            group_key, registry=registry)
        return routed

    def coverage_report(self, group_key: str, *,
                        registry: Any = None) -> dict[str, Any]:
        if self.bot is not None:
            report = self.bot.coverage_report(
                group_key, registry=registry)
            if report["mode"] == "bot_mtproto":
                if self.companion is not None:
                    consent = self.companion.store.consent(
                        str(group_key))
                    report["companion_consent"] = (
                        consent.state(self.companion._clock())
                        if consent else "absent")
                return report
        if self.companion is not None:
            return self.companion.coverage_report(
                group_key, registry=registry)
        # Neither route exists (bot-only deployment): coverage is
        # the registry's own, labelled bot-only — never a crash,
        # never an implied-complete roster.
        group = str(group_key)
        cov = dict(registry.coverage(group)) \
            if registry is not None else {
                "group_key": group, "known": 0,
                "roster_total": None,
                "roster_total_unknown": True,
                "unknown_count": None,
                "unknown_label": "unknown — no roster "
                                 "enumeration route",
                "complete": False, "coverage": "incomplete",
                "source": "", "note": "",
                "last_reconcile_at": None}
        cov.update({
            "mode": "bot_only",
            "inactive_basis": "last seen by the bot since she "
                              "was added — pre-existing silent "
                              "members are not enumerated",
            "limitation": BOT_ONLY_LIMITATION})
        return cov


# -- MTProto session lifecycle + periodic runtime (wave 19) ----------
#
# The engines above consume *sync* source protocols; a real
# MTProto client is async, lives on its own loop, dies, floods,
# and gets its session revoked.  Before wave 19 nothing bridged
# the two — the integrator had to hand-roll session start/stop,
# async->sync, reconnect, flood classification and the periodic
# driver, which is exactly how roster sync stayed unwired while
# /rminactive scanned speakers.  This section is that bridge,
# with credentials still referenced-never-held: the integrator
# injects ``client_factory(provisioning) -> client`` and resolves
# vault references inside it; this module never sees a secret.
#
# Client duck-type (any subset; sync or async methods both work):
#   start()/connect()            begin the session
#   disconnect()/close()/stop()  end it
#   is_connected()/healthy()     liveness
#   bot_status(group) / companion_status(group) / get_permissions
#   fetch_participants_page(group, offset, limit, filter)
#   fetch_participants(group, cursor, limit)
#   get_participants(group, offset=, limit=)   raw page fallback
#   add_event_handler(fn)/set_update_handler(fn)  peer updates
# Raw client errors are classified: flood-waits (``seconds``
# attribute, FloodWait class names, ``FLOOD_WAIT_123`` /
# "retry after N" messages) become :class:`FloodWaitError` the
# engines honour in full; auth-dead errors stop retrying until
# an operator ``reset()`` (re-provisioning), labelled — never a
# hot reconnect loop against a revoked session.

_AUTH_DEAD_MARKERS = (
    "authkeyunregistered", "auth_key_unregistered",
    "sessionrevoked", "session_revoked", "unauthorized",
    "authkeyinvalid", "userdeactivated", "bot_method_invalid",
    "access_token_invalid", "phone_number_invalid")
_FLOOD_RE = re.compile(
    r"(?:flood[_ ]?wait[_ ]?|retry after |wait )(\d+)",
    re.IGNORECASE)


def classify_mtproto_error(exc: BaseException) -> Exception:
    """Raw client error -> the engines' error law.  Flood-waits
    keep their seconds; everything else is a transient
    :class:`CompanionSourceError` (auth-dead is marked on the
    exception as ``auth_dead`` for the session lifecycle)."""
    if isinstance(exc, FloodWaitError):
        return exc
    seconds = getattr(exc, "seconds", None)
    name = type(exc).__name__.lower()
    if seconds is not None and "flood" in name:
        return FloodWaitError(float(seconds), str(exc))
    match = _FLOOD_RE.search(str(exc))
    if match and ("flood" in name or "flood" in str(exc).lower()
                  or "retry after" in str(exc).lower()):
        return FloodWaitError(float(match.group(1)), str(exc))
    out = CompanionSourceError(str(exc) or name)
    haystack = name + " " + str(exc).lower()
    out.auth_dead = any(m in haystack  # type: ignore[attr-defined]
                        for m in _AUTH_DEAD_MARKERS)
    return out


@dataclass
class MtprotoSessionConfig:
    """Session lifecycle pacing: lazy start, single-flight,
    exponential reconnect backoff, per-call timeout."""

    call_timeout_s: float = 30.0
    start_cooldown_s: float = 60.0
    reconnect_backoff_base_s: float = 5.0
    reconnect_backoff_cap_s: float = 900.0

    def validated(self) -> "MtprotoSessionConfig":
        self.call_timeout_s = max(0.1, float(self.call_timeout_s))
        self.start_cooldown_s = max(
            0.0, float(self.start_cooldown_s))
        self.reconnect_backoff_base_s = max(
            0.0, float(self.reconnect_backoff_base_s))
        self.reconnect_backoff_cap_s = max(
            self.reconnect_backoff_base_s,
            float(self.reconnect_backoff_cap_s))
        return self


class MtprotoSessionSource:
    """One MTProto session's lifecycle + the engines' source
    protocols, over an injected client factory.

    ``role="bot"`` serves :class:`BotParticipantSource`;
    ``role="companion"`` serves :class:`ParticipantSource`; both
    verb sets are implemented either way so one session object
    can be handed to whichever engine the integrator builds.
    Construction touches no network: the client is created and
    started lazily on first use (or explicit :meth:`start`),
    exactly once even under concurrent first calls, on a
    dedicated loop thread so async clients never block — or get
    blocked by — the caller's loop.  :meth:`stop` is idempotent
    and a stopped session restarts cleanly on next use unless it
    is auth-dead, which needs :meth:`reset` after the operator
    re-provisions.
    """

    def __init__(self, client_factory: Callable[..., Any], *,
                 provisioning: BotMtprotoProvisioning | None = None,
                 role: str = "bot",
                 config: MtprotoSessionConfig | None = None,
                 identity: IdentityLedger | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._factory = client_factory
        self.provisioning = provisioning
        self.role = role if role in ("bot", "companion") else "bot"
        self.config = (config or MtprotoSessionConfig()).validated()
        self.identity = identity
        self._clock = clock
        self._lock = threading.RLock()
        self._client: Any = None
        self._loop: Any = None
        self._thread: Any = None
        self._state = "cold"  # cold|ready|cooldown|auth_dead|stopped
        self._failures = 0
        self._next_retry_at = 0.0
        self._last_error = ""
        self._started_at: float | None = None
        self._generation = 0
        self._update_handlers: list[Callable[[Any], Any]] = []

    # -- lifecycle ---------------------------------------------------

    def health(self) -> dict[str, Any]:
        """Session truth for status surfaces: state, failures,
        retry time, error *kind* — never a credential, never a
        session path."""
        with self._lock:
            connected = False
            if self._client is not None:
                probe = getattr(self._client, "is_connected",
                                None) or getattr(
                    self._client, "healthy", None)
                try:
                    connected = bool(probe()) if callable(probe) \
                        else self._state == "ready"
                except Exception:  # noqa: BLE001
                    connected = False
            return {
                "role": self.role,
                "state": self._state if not (
                    self._state == "ready" and not connected)
                else "degraded",
                "connected": connected,
                "consecutive_failures": self._failures,
                "next_retry_at": self._next_retry_at or None,
                "last_error": self._last_error,
                "started_at": self._started_at,
                "generation": self._generation,
                "provisioning": (self.provisioning.to_dict()
                                 if self.provisioning
                                 else None)}

    def _backoff(self) -> float:
        cfg = self.config
        return max(cfg.start_cooldown_s,
                   min(cfg.reconnect_backoff_cap_s,
                       cfg.reconnect_backoff_base_s
                       * (2 ** max(0, self._failures - 1))))

    def start(self) -> dict[str, Any]:
        """Explicit start (also the lazy first-use path).
        Single-flight: concurrent starters share one client."""
        with self._lock:
            if self._state == "ready" and self._client is not None:
                return {"ok": True, "outcome": "already_ready",
                        **self.health()}
            if self._state == "auth_dead":
                return {"ok": False, "outcome": "auth_dead",
                        "error": "session authorization is dead "
                                 "— re-provision, then reset()",
                        **self.health()}
            now = self._clock()
            if now < self._next_retry_at:
                return {"ok": False, "outcome": "cooldown",
                        "retry_at": self._next_retry_at,
                        **self.health()}
            if self.provisioning is not None \
                    and not self.provisioning.ready:
                self._state = "cold"
                return {"ok": False,
                        "outcome": "not_provisioned",
                        "error": "missing: " + ", ".join(
                            self.provisioning.missing()),
                        **self.health()}
            try:
                try:
                    client = self._factory(self.provisioning)
                except TypeError:
                    client = self._factory()
            except Exception as exc:  # noqa: BLE001 - labelled
                return self._start_failed(exc)
            loop = asyncio.new_event_loop()
            thread = threading.Thread(
                target=self._run_loop, args=(loop,), daemon=True,
                name=f"mtproto-session-{self.role}")
            thread.start()
            self._client, self._loop, self._thread = \
                client, loop, thread
            try:
                starter = getattr(client, "start", None) \
                    or getattr(client, "connect", None)
                if callable(starter):
                    self._call_on_loop(lambda: starter())
            except Exception as exc:  # noqa: BLE001 - labelled
                self._teardown_locked()
                return self._start_failed(exc)
            self._state = "ready"
            self._failures = 0
            self._last_error = ""
            self._started_at = self._clock()
            self._generation += 1
            self._wire_update_handler(client)
            return {"ok": True, "outcome": "started",
                    **self.health()}

    def _start_failed(self, exc: BaseException) -> dict[str, Any]:
        classified = classify_mtproto_error(exc)
        self._failures += 1
        self._last_error = str(classified)
        if getattr(classified, "auth_dead", False):
            self._state = "auth_dead"
            self._next_retry_at = 0.0
            return {"ok": False, "outcome": "auth_dead",
                    "error": self._last_error, **self.health()}
        self._state = "cooldown"
        self._next_retry_at = self._clock() + self._backoff()
        return {"ok": False, "outcome": "start_failed",
                "error": self._last_error,
                "retry_at": self._next_retry_at, **self.health()}

    @staticmethod
    def _run_loop(loop: Any) -> None:
        asyncio.set_event_loop(loop)
        try:
            loop.run_forever()
        finally:
            loop.close()

    def _teardown_locked(self) -> None:
        client, loop = self._client, self._loop
        self._client = self._loop = self._thread = None
        if client is not None and loop is not None:
            closer = getattr(client, "disconnect", None) \
                or getattr(client, "close", None) \
                or getattr(client, "stop", None)
            if callable(closer):
                try:
                    self._call_on_loop(lambda: closer(),
                                       loop=loop, timeout=5.0)
                except Exception:  # noqa: BLE001 - best effort
                    pass
        if loop is not None:
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> dict[str, Any]:
        """Idempotent stop.  The next use restarts the session
        (unless auth-dead — that state survives stop, by
        design: stopping must not launder a revoked session
        into a retry loop)."""
        with self._lock:
            self._teardown_locked()
            if self._state != "auth_dead":
                self._state = "stopped"
            self._started_at = None
            return {"ok": True, "outcome": "stopped",
                    **self.health()}

    def reset(self) -> dict[str, Any]:
        """Operator reset after re-provisioning: clears
        auth-dead/cooldown so the next use starts fresh."""
        with self._lock:
            self._teardown_locked()
            self._state = "cold"
            self._failures = 0
            self._next_retry_at = 0.0
            self._last_error = ""
            return {"ok": True, "outcome": "reset",
                    **self.health()}

    def __enter__(self) -> "MtprotoSessionSource":
        self.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    # -- call plumbing -------------------------------------------------

    def _call_on_loop(self, make: Callable[[], Any], *,
                      loop: Any = None,
                      timeout: float | None = None) -> Any:
        loop = loop or self._loop
        assert loop is not None

        async def _run() -> Any:
            out = make()
            if inspect.isawaitable(out):
                return await out
            return out

        future = asyncio.run_coroutine_threadsafe(_run(), loop)
        return future.result(
            timeout=timeout or self.config.call_timeout_s)

    def _call(self, verb: str, *args: Any, **kwargs: Any) -> Any:
        """One client call with lifecycle: lazy start, classified
        errors, dead-session detection.  Raises the engines'
        error types — FloodWaitError / CompanionSourceError —
        so pacing law upstream applies unchanged."""
        started = self.start()
        if not started.get("ok"):
            if started.get("outcome") == "cooldown":
                raise FloodWaitError(
                    max(0.0, float(started.get("retry_at")
                                   or self._clock())
                        - self._clock()),
                    "MTProto session start is cooling down "
                    "after a failure; honouring the backoff")
            raise CompanionSourceError(
                started.get("error")
                or f"MTProto session {started.get('outcome')}")
        with self._lock:
            client = self._client
        fn = getattr(client, verb, None)
        if not callable(fn):
            raise CompanionSourceError(
                f"MTProto client has no {verb} verb")
        try:
            return self._call_on_loop(lambda: fn(*args, **kwargs))
        except Exception as exc:  # noqa: BLE001 - classified
            classified = classify_mtproto_error(exc)
            with self._lock:
                self._last_error = str(classified)
                if getattr(classified, "auth_dead", False):
                    self._teardown_locked()
                    self._state = "auth_dead"
                elif not isinstance(classified, FloodWaitError):
                    self._failures += 1
            raise classified from exc

    def _call_first(self, verbs: tuple[str, ...], *args: Any,
                    **kwargs: Any) -> Any:
        started = self.start()
        if not started.get("ok"):
            # Reuse _call's error law via a verb that will not
            # be reached: start() already failed above, so raise
            # the same classified shape directly.
            if started.get("outcome") == "cooldown":
                raise FloodWaitError(
                    max(0.0, float(started.get("retry_at")
                                   or self._clock())
                        - self._clock()),
                    "MTProto session start is cooling down")
            raise CompanionSourceError(
                started.get("error")
                or f"MTProto session {started.get('outcome')}")
        with self._lock:
            client = self._client
        for verb in verbs:
            if callable(getattr(client, verb, None)):
                return self._call(verb, *args, **kwargs)
        raise CompanionSourceError(
            "MTProto client has none of the verbs "
            + "/".join(verbs))

    # -- BotParticipantSource ------------------------------------------

    def bot_status(self, group_key: str) -> Any:
        return self._call_first(
            ("bot_status", "get_permissions", "my_status"),
            str(group_key))

    def fetch_participants_page(self, group_key: str, *,
                                offset: int = 0, limit: int = 200,
                                filter: str = "recent") -> Any:
        try:
            return self._call(
                "fetch_participants_page", str(group_key),
                offset=offset, limit=limit, filter=filter)
        except CompanionSourceError as exc:
            if "no fetch_participants_page verb" not in str(exc):
                raise
        # Raw-client fallback: get_participants(group, offset,
        # limit) pages; a mapping/list page passes through the
        # engine's coercion (hidden-member honesty intact).
        return self._call_first(
            ("get_participants", "iter_participants_page"),
            str(group_key), offset=offset, limit=limit)

    # -- ParticipantSource (companion) ----------------------------------

    def companion_status(self, group_key: str) -> Any:
        return self._call_first(
            ("companion_status", "bot_status",
             "get_permissions", "my_status"), str(group_key))

    def fetch_participants(self, group_key: str, *,
                           cursor: Any = None,
                           limit: int = 200) -> Any:
        try:
            return self._call(
                "fetch_participants", str(group_key),
                cursor=cursor, limit=limit)
        except CompanionSourceError as exc:
            if "no fetch_participants verb" not in str(exc):
                raise
        offset = int(cursor or 0)
        page = self.fetch_participants_page(
            group_key, offset=offset, limit=limit)
        coerced = BotParticipantPage.coerce(
            page, offset=offset, limit=limit)
        return ParticipantPage(
            rows=coerced.rows, next_cursor=coerced.next_offset,
            roster_total=coerced.count)

    # -- peer updates -----------------------------------------------------

    def on_peer_update(self, handler: Callable[[Any], Any]
                       ) -> None:
        """Register a peer-update handler (announcement
        delivery, logging).  Handlers are isolated: one raising
        never breaks the session or the other handlers."""
        with self._lock:
            self._update_handlers.append(handler)

    def _wire_update_handler(self, client: Any) -> None:
        registrar = getattr(client, "set_update_handler", None) \
            or getattr(client, "add_event_handler", None)
        if callable(registrar):
            try:
                registrar(self.dispatch_peer_update)
            except Exception:  # noqa: BLE001 - updates optional
                pass

    def dispatch_peer_update(self, update: Any, *,
                             at: float | None = None
                             ) -> dict[str, Any]:
        """One pushed peer update -> identity ledger (when
        wired) + registered handlers.  Returns the ledger
        result (changes/announcements) for the caller to
        deliver; this module never sends."""
        now = self._clock() if at is None else float(at)
        result: dict[str, Any] = {
            "recorded": False,
            "reason": "no identity ledger wired",
            "changes": [], "announcements": []}
        if self.identity is not None:
            result = self.identity.observe_peer_update(
                update, at=now)
        with self._lock:
            handlers = list(self._update_handlers)
        for handler in handlers:
            try:
                handler(update)
            except Exception:  # noqa: BLE001 - isolated
                pass
        return result


# -- exactly-once announcement delivery --------------------------------

_OUTBOX_SCHEMA = """
CREATE TABLE IF NOT EXISTS announcement_outbox (
    claim_key TEXT PRIMARY KEY,
    group_key TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'sending',
    claimed_at REAL NOT NULL,
    sent_at REAL);
CREATE INDEX IF NOT EXISTS idx_outbox_claimed
    ON announcement_outbox(claimed_at);
"""


class AnnouncementOutbox:
    """Durable exactly-once claim ledger for announcements.

    Roster/identity announcements are produced by whichever
    route enumerated and redelivered by retries, overlapping
    ticks and restarts; a group must see each once.  Delivery
    claims before sending (atomic INSERT), marks sent after;
    a duplicate claim is skipped, a sender failure releases the
    claim for retry, and a claim stranded in ``sending`` by a
    crash goes stale and is reclaimable — labelled, because a
    crash *during* send is the one window where the platform
    may have accepted a message the ledger cannot prove.
    """

    def __init__(self, store: ConsentStore, *,
                 claim_lease_s: float = 300.0,
                 retention_s: float = 30 * _DAY_S,
                 clock: Callable[[], float] = time.time) -> None:
        self._store = store
        self._lease_s = max(1.0, float(claim_lease_s))
        self._retention_s = max(self._lease_s,
                                float(retention_s))
        self._clock = clock
        with store._lock:
            store._db.executescript(_OUTBOX_SCHEMA)
            store._db.commit()

    @staticmethod
    def claim_key(announcement: Mapping[str, Any]) -> str:
        group = str(announcement.get("group_key") or "")
        explicit = str(announcement.get("id")
                       or announcement.get("announcement_id")
                       or "")
        if explicit:
            # Tenant-scoped (R56-11): the same announcement id
            # in two groups is two announcements.
            return hashlib.sha256(
                f"id\x00{group}\x00{explicit}".encode()
            ).hexdigest()
        at = announcement.get("at")
        if at in (None, ""):
            # No event identity at all: this occurrence cannot
            # be told apart from a distinct identical event
            # (another Sam joining next week), so it must not
            # suppress one.  Producers mint ids (the identity
            # ledger does); an identity-less announcement
            # delivers as its own occurrence.
            return hashlib.sha256(
                f"occurrence\x00{group}\x00"
                f"{secrets.token_hex(16)}".encode()).hexdigest()
        return hashlib.sha256("\x00".join([
            group,
            str(announcement.get("kind") or ""),
            str(announcement.get("text") or ""),
            str(at),
        ]).encode()).hexdigest()

    def deliver(self, announcements: Iterable[Mapping[str, Any]],
                sender: Callable[[str, Mapping[str, Any]], Any],
                *, at: float | None = None) -> dict[str, Any]:
        """``sender(group_key, announcement)`` per announcement,
        exactly once.  Tenant isolation: an announcement is only
        ever sent to its own ``group_key``."""
        now = self._clock() if at is None else float(at)
        sent = duplicates = failed = 0
        results: list[dict[str, Any]] = []
        for announcement in announcements:
            group = str(announcement.get("group_key") or "")
            if not group:
                failed += 1
                results.append({"ok": False,
                                "outcome": "no_group"})
                continue
            key = self.claim_key(announcement)
            verdict = self._claim(key, group,
                                  str(announcement.get("kind")
                                      or ""), now)
            if verdict != "claimed":
                duplicates += 1
                results.append({"ok": True, "group_key": group,
                                "outcome": verdict,
                                "duplicate": True})
                continue
            try:
                sender(group, announcement)
            except Exception as exc:  # noqa: BLE001 - labelled
                self._release(key)
                failed += 1
                results.append({"ok": False, "group_key": group,
                                "outcome": "send_failed",
                                "error": str(exc)})
                continue
            self._mark_sent(key, now)
            sent += 1
            results.append({"ok": True, "group_key": group,
                            "outcome": "sent"})
        self._prune(now)
        return {"ok": failed == 0, "sent": sent,
                "duplicates": duplicates, "failed": failed,
                "results": results}

    def _claim(self, key: str, group: str, kind: str,
               now: float) -> str:
        store = self._store
        with store._lock:
            try:
                store._db.execute(
                    "INSERT INTO announcement_outbox"
                    " (claim_key, group_key, kind, state,"
                    "  claimed_at) VALUES (?,?,?,'sending',?)",
                    (key, group, kind, now))
                store._db.commit()
                return "claimed"
            except sqlite3.IntegrityError:
                store._db.rollback()
            row = store._db.execute(
                "SELECT state, claimed_at FROM"
                " announcement_outbox WHERE claim_key=?",
                (key,)).fetchone()
            if row is None:
                return self._claim(key, group, kind, now)
            if row["state"] == "sent":
                return "duplicate"
            if now - float(row["claimed_at"]) < self._lease_s:
                return "inflight"
            cur = store._db.execute(
                "UPDATE announcement_outbox SET claimed_at=?,"
                " group_key=?, kind=? WHERE claim_key=?"
                " AND state='sending' AND claimed_at=?",
                (now, group, kind, key, row["claimed_at"]))
            store._db.commit()
            return "claimed" if cur.rowcount else "inflight"

    def _release(self, key: str) -> None:
        store = self._store
        with store._lock:
            store._db.execute(
                "DELETE FROM announcement_outbox"
                " WHERE claim_key=? AND state='sending'", (key,))
            store._db.commit()

    def _mark_sent(self, key: str, now: float) -> None:
        store = self._store
        with store._lock:
            store._db.execute(
                "UPDATE announcement_outbox SET state='sent',"
                " sent_at=? WHERE claim_key=?", (now, key))
            store._db.commit()

    def _prune(self, now: float) -> None:
        store = self._store
        with store._lock:
            store._db.execute(
                "DELETE FROM announcement_outbox"
                " WHERE state='sent' AND sent_at < ?",
                (now - self._retention_s,))
            store._db.commit()


# -- periodic reconcile driver ------------------------------------------

_DRIVER_SCHEMA = """
CREATE TABLE IF NOT EXISTS sync_runtime_state (
    group_key TEXT PRIMARY KEY,
    next_sync_at REAL,
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_outcome TEXT NOT NULL DEFAULT '',
    last_route TEXT NOT NULL DEFAULT '',
    last_attempt_at REAL,
    lease_until REAL,
    lease_owner TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL);
"""


class RegistrySyncRuntime:
    """The periodic roster-sync driver the upkeep lane calls.

    Wraps :class:`RosterSyncRouter` + the member registry (+
    optional session lifecycles and announcement sender) into
    one ``tick(groups)`` with production properties the raw
    engines lack: due-group fairness (most-overdue first, cap
    per tick so the interactive lane never waits behind a
    sweep), a durable per-group lease (overlapping ticks /
    processes sync a group exactly once), persisted next-due +
    exponential failure backoff honouring flood/rate-limit
    ``retry_at`` in full, per-tenant isolation (only the groups
    handed in are ever touched — no dialog enumeration, ever),
    and exactly-once announcement delivery.  Hidden-member
    coverage honesty is the engines'; the driver surfaces it
    per group and never upgrades it.
    """

    def __init__(self, router: RosterSyncRouter, registry: Any,
                 store: ConsentStore, *,
                 sessions: Iterable[MtprotoSessionSource] = (),
                 announcement_sender: Callable[..., Any] | None
                 = None,
                 sync_interval_s: float = DAILY_RECONCILE_INTERVAL_S,
                 max_groups_per_tick: int = 20,
                 failure_backoff_base_s: float = 60.0,
                 failure_backoff_cap_s: float = 3600.0,
                 lease_s: float = 900.0,
                 clock: Callable[[], float] = time.time) -> None:
        self.router = router
        self.registry = registry
        self.store = store
        self.sessions = list(sessions)
        self._sender = announcement_sender
        self.sync_interval_s = max(0.0, float(sync_interval_s))
        self.max_groups_per_tick = max(1, int(max_groups_per_tick))
        self._backoff_base = max(0.0, float(failure_backoff_base_s))
        self._backoff_cap = max(self._backoff_base,
                                float(failure_backoff_cap_s))
        self._lease_s = max(1.0, float(lease_s))
        self._clock = clock
        self._owner = secrets.token_hex(8)
        self.outbox = AnnouncementOutbox(store, clock=clock)
        with store._lock:
            store._db.executescript(_DRIVER_SCHEMA)
            store._db.commit()

    # -- lifecycle -----------------------------------------------------

    def start(self) -> dict[str, Any]:
        """Start every wired session (lazy anyway on first sync;
        explicit start surfaces provisioning truth at boot)."""
        return {"sessions": [s.start() for s in self.sessions]}

    def stop(self) -> dict[str, Any]:
        return {"sessions": [s.stop() for s in self.sessions]}

    def health(self) -> dict[str, Any]:
        return {"sessions": [s.health() for s in self.sessions],
                "routes": {
                    "bot_mtproto": self.router.bot is not None,
                    "companion":
                        self.router.companion is not None}}

    # -- state -----------------------------------------------------------

    def _state(self, group: str) -> dict[str, Any]:
        with self.store._lock:
            row = self.store._db.execute(
                "SELECT * FROM sync_runtime_state"
                " WHERE group_key=?", (group,)).fetchone()
        return dict(row) if row else {
            "group_key": group, "next_sync_at": None,
            "consecutive_failures": 0, "last_outcome": "",
            "last_route": "", "lease_until": None}

    def _save(self, group: str, now: float, *,
              next_at: float | None, failures: int,
              outcome: str, route: str) -> None:
        with self.store._lock:
            self.store._db.execute(
                "INSERT INTO sync_runtime_state (group_key,"
                " next_sync_at, consecutive_failures,"
                " last_outcome, last_route, last_attempt_at,"
                " lease_until, lease_owner, updated_at)"
                " VALUES (?,?,?,?,?,?,NULL,'',?)"
                " ON CONFLICT(group_key) DO UPDATE SET"
                " next_sync_at=excluded.next_sync_at,"
                " consecutive_failures="
                "  excluded.consecutive_failures,"
                " last_outcome=excluded.last_outcome,"
                " last_route=excluded.last_route,"
                " last_attempt_at=excluded.last_attempt_at,"
                # Owner-checked lease clear (R56-9): a stale
                # tick must not clear the next owner's lease.
                " lease_until=CASE WHEN"
                "  sync_runtime_state.lease_owner=?"
                "  THEN NULL ELSE sync_runtime_state.lease_until"
                "  END,"
                " lease_owner=CASE WHEN"
                "  sync_runtime_state.lease_owner=?"
                "  THEN '' ELSE sync_runtime_state.lease_owner"
                "  END,"
                " updated_at=excluded.updated_at",
                (group, next_at, failures, outcome, route,
                 now, now, self._owner, self._owner))
            self.store._db.commit()

    def _lease(self, group: str, now: float) -> bool:
        with self.store._lock:
            self.store._db.execute(
                "INSERT OR IGNORE INTO sync_runtime_state"
                " (group_key, updated_at) VALUES (?,?)",
                (group, now))
            cur = self.store._db.execute(
                "UPDATE sync_runtime_state SET lease_until=?,"
                " lease_owner=?, updated_at=? WHERE group_key=?"
                " AND (lease_until IS NULL OR lease_until <= ?)",
                (now + self._lease_s, self._owner, now,
                 group, now))
            self.store._db.commit()
            return bool(cur.rowcount)

    def _backoff(self, failures: int) -> float:
        return min(self._backoff_cap,
                   self._backoff_base
                   * (2 ** max(0, failures - 1)))

    def _renew_lease(self, group: str, now: float) -> bool:
        """Extend OUR lease (owner-checked)."""
        with self.store._lock:
            cur = self.store._db.execute(
                "UPDATE sync_runtime_state SET lease_until=?,"
                " updated_at=? WHERE group_key=?"
                " AND lease_owner=? AND lease_until IS NOT NULL",
                (now + self._lease_s, now, group, self._owner))
            self.store._db.commit()
            return bool(cur.rowcount)

    def _start_lease_renewer(self, group: str) -> None:
        """Renew the lease during a long enumeration (R56-9)
        so exactly-once holds past one lease window.
        Self-terminates when the lease clears or moves."""
        interval = max(0.05, min(60.0, self._lease_s / 3.0))
        deadline = time.monotonic() + max(self._lease_s * 40,
                                          3600.0)

        def _run() -> None:
            while time.monotonic() < deadline:
                time.sleep(interval)
                try:
                    if not self._renew_lease(group,
                                             self._clock()):
                        return
                except Exception:  # noqa: BLE001 - best-effort
                    return

        threading.Thread(target=_run, daemon=True,
                         name="roster-lease-renew").start()

    def due_groups(self, groups: Iterable[str], *,
                   at: float | None = None) -> list[str]:
        """Due groups, most-overdue first.  Duplicates deduped
        order-preserving (R56-7); never-synced groups score
        by tenant first-seen (else now) — never 0.0, which
        starved overdue tenants behind new groups (R56-8)."""
        now = self._clock() if at is None else float(at)
        candidates = list(dict.fromkeys(str(g) for g in groups))
        scored: list[tuple[float, int, str]] = []
        for index, group in enumerate(candidates):
            next_at = self._state(group).get("next_sync_at")
            if next_at is None:
                first_seen = None
                probe = getattr(self.registry,
                                "group_first_seen", None)
                if callable(probe):
                    try:
                        first_seen = probe(group)
                    except Exception:  # noqa: BLE001
                        first_seen = None
                score = min(float(first_seen), now) \
                    if first_seen is not None else now
                scored.append((score, index, group))
            elif float(next_at) <= now:
                scored.append((float(next_at), index, group))
        scored.sort()
        return [g for _, _, g in scored]

    # -- the tick ---------------------------------------------------------

    def sync_group(self, group_key: str, *,
                   force: bool = False,
                   at: float | None = None) -> dict[str, Any]:
        """One group now (``force`` = admin sync-now: skips due,
        never the lease, consent, policy or flood law)."""
        now = self._clock() if at is None else float(at)
        group = str(group_key)
        state = self._state(group)
        if not force:
            next_at = state.get("next_sync_at")
            if next_at is not None and float(next_at) > now:
                return {"ok": True, "group_key": group,
                        "outcome": "not_due",
                        "next_sync_at": float(next_at),
                        "coverage": self.router.coverage_report(
                            group, registry=self.registry)}
        if not self._lease(group, now):
            return {"ok": True, "group_key": group,
                    "outcome": "lease_held",
                    "note": "another tick/process is syncing "
                            "this group — exactly once"}
        self._start_lease_renewer(group)
        failures = int(state.get("consecutive_failures") or 0)
        try:
            routed = self.router.sync_into_registry(
                self.registry, group, force=force)
        except Exception as exc:  # noqa: BLE001 - labelled
            failures += 1
            next_at = now + self._backoff(failures)
            self._save(group, now, next_at=next_at,
                       failures=failures, outcome="error",
                       route="")
            return {"ok": False, "group_key": group,
                    "outcome": "error",
                    "error": f"roster sync failed: {exc}",
                    "next_sync_at": next_at,
                    "coverage": self.router.coverage_report(
                        group, registry=self.registry)}
        route = str(routed.get("route") or "bot_only")
        sync = routed.get("sync") or {}
        attempts = routed.get("attempts") or []
        retry_at = sync.get("retry_at") or next(
            (a.get("retry_at") for a in attempts
             if a.get("retry_at")), None)
        available = bool(sync.get("available"))
        announcements = routed.get("announcements") or []
        delivery = None
        if announcements and self._sender is not None:
            delivery = self.outbox.deliver(
                announcements, self._sender, at=now)
        if available:
            next_at = now + self.sync_interval_s
            self._save(group, now, next_at=next_at, failures=0,
                       outcome=str(sync.get("outcome")
                                   or "synced"),
                       route=route)
            outcome = str(sync.get("outcome") or "synced")
            ok = True
        else:
            failures += 1
            # Flood / rate-limit retry_at is honoured in full —
            # never retried early, never routed around.
            next_at = float(retry_at) if retry_at else \
                now + self._backoff(failures)
            outcome = str(sync.get("outcome")
                          or (attempts[-1].get("outcome")
                              if attempts else "bot_only"))
            self._save(group, now, next_at=next_at,
                       failures=failures, outcome=outcome,
                       route=route)
            ok = False
        return {"ok": ok, "group_key": group,
                "outcome": outcome, "route": route,
                "next_sync_at": next_at,
                "attempts": attempts,
                "announcements": announcements,
                "delivery": delivery,
                "reconcile": routed.get("reconcile"),
                "coverage": routed.get("coverage")}

    def tick(self, groups: Iterable[str], *,
             max_groups: int | None = None,
             at: float | None = None) -> dict[str, Any]:
        """The upkeep-lane call over the integrator's claimed
        groups.  Most-overdue first, capped, per-tenant
        isolation: one group's flood/failure never blocks or
        touches another."""
        now = self._clock() if at is None else float(at)
        cap = max(1, int(max_groups)) if max_groups \
            else self.max_groups_per_tick
        due = self.due_groups(groups, at=now)
        results: dict[str, Any] = {}
        for group in due[:cap]:
            results[group] = self.sync_group(group, at=now)
        return {
            "ok": all(r.get("ok") for r in results.values()),
            "at": now, "due": len(due),
            "attempted": len(results),
            "deferred": max(0, len(due) - len(results)),
            "synced": sum(1 for r in results.values()
                          if r.get("outcome")
                          in ("synced", "truncated")),
            "failed": sum(1 for r in results.values()
                          if not r.get("ok")),
            "groups": results,
            "health": self.health()}

    def observe_peer_update(self, update: Any, *,
                            at: float | None = None
                            ) -> dict[str, Any]:
        """Peer update -> identity ledger -> exactly-once
        announcement delivery (when a sender is wired)."""
        now = self._clock() if at is None else float(at)
        ledger = None
        if self.router.bot is not None:
            ledger = self.router.bot.identity
        elif self.router.companion is not None:
            ledger = self.router.companion.identity
        if ledger is None:
            return {"recorded": False,
                    "reason": "no identity ledger wired",
                    "changes": [], "announcements": []}
        result = ledger.observe_peer_update(update, at=now)
        if result.get("announcements") \
                and self._sender is not None:
            result = {**result, "delivery": self.outbox.deliver(
                result["announcements"], self._sender, at=now)}
        return result

    def status(self, groups: Iterable[str], *,
               at: float | None = None) -> dict[str, Any]:
        now = self._clock() if at is None else float(at)
        out: dict[str, Any] = {}
        for group in dict.fromkeys(str(g) for g in groups):
            state = self._state(group)
            out[group] = {
                "next_sync_at": state.get("next_sync_at"),
                "due": group in self.due_groups([group], at=now),
                "consecutive_failures":
                    int(state.get("consecutive_failures") or 0),
                "last_outcome": state.get("last_outcome") or "",
                "last_route": state.get("last_route") or "",
                "coverage": self.router.coverage_report(
                    group, registry=self.registry)}
        return {"ok": True, "at": now, "groups": out,
                "health": self.health()}

