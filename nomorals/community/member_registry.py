"""Community member registry — every member, not only speakers.

The bug this department exists to kill (owner report, wave 17):
moderation could not tell who was in a group.  A member only
registered when they texted, so the roster was speakers-only and
``/rminactive 25`` truthfully scanned that partial roster, found
nobody, and reported "nothing" — while silent members who had
never texted were invisible to it.  Groups were decoration.

Root-cause fix, in one standalone department:

* **Registration is automatic and universal.**  Join / service
  events register a member the moment they arrive; activity
  events (message, reaction, button tap) register-or-touch;
  and a periodic **roster reconcile** enumerates the platform's
  own participant list where one exists (userbot / MTProto
  ``iter_participants`` via ``admin_members_full``, WhatsApp
  bridge ``group_participants``), so silent never-texted members
  are registered by enumeration, not by speech.  Existing groups
  backfill from a roster fetch and/or the legacy speaker ledger.
* **Coverage is labelled, never implied.**  The Bot API has no
  member list and no last-seen.  On that surface coverage is
  ``incomplete`` with the limitation named, the unknown-member
  count is ``None`` labelled unknown (never ``0``), and an
  inactivity scan with no candidates says *unknown*, not
  "no inactive members".  Absence of evidence is reported as
  absence of evidence.
* **Activity truth, per member:** first seen, joined-at (when
  the platform / join event actually gives one), last *group*
  activity (message / reaction / join / button, with kind), and
  account last-seen **only** where the platform exposes it
  (MTProto ``was_online`` / status class).  Where it does not,
  the field is ``None`` with an explicit unknown reason — never
  ``0``, never epoch, never a guess dressed as a timestamp.
  A last-seen *class* (recently / last week / last month) can
  only rescue a member from an inactivity verdict, never convict.
* **Canonical identity across surfaces.**  One person seen as a
  Telegram id, a WhatsApp JID and a WhatsApp LID is one canonical
  member when a strong key links them (platform id, or phone —
  stored only as an HMAC, **never rendered** in group-facing
  text or candidate labels).  Display-name variants accumulate
  as aliases on the canonical record.  A name alone never
  auto-merges two accounts (names collide and usernames transfer);
  name-only matches surface as merge *candidates* for an explicit
  :meth:`MemberRegistry.merge_identities` call.
* **Durable store:** sqlite (WAL) under ``$NM_HOME/data/`` by
  default, path parameterised for tests and embedders.  Removal
  audit is an exactly-once ledger: a plan's confirm token is
  single-use and hashed at rest, each removal is claimed in the
  ledger *before* the injected remover runs, and re-executing a
  consumed plan replays the recorded outcome without calling the
  remover again.
* **``/rminactive`` core API** (:meth:`MemberRegistry.rminactive`):
  dry-run by default; reports coverage (known X of roster Y,
  unknown count or unknown-labelled), candidates with their
  evidence basis, members who cannot be judged and why, and the
  exempt (owner / admins / bots / self) unless explicitly
  included.  Execution requires the confirm token (or the
  declared button action carrying it), re-validates every
  candidate at act time, and audits each removal exactly once
  through the injected remover.

Isolation contract (``nomorals.community``): stdlib only, no
owner data, no memory/accounts/connectors imports.  Participants
are identified only by what arrives with platform events.  Phone
numbers, when a surface exposes them (WhatsApp JIDs), are hashed
on entry and never stored or rendered in clear.

Integrator wiring (the runtime owns these call sites; this module
deliberately edits none of them):

1. Construct once: ``MemberRegistry()`` (or ``data_dir=...``).
2. Every group message / reaction / button: ``observe_activity``.
3. Join/leave/service updates: ``observe_service_event`` (or
   ``observe_join`` / ``observe_leave`` directly).
4. Periodic upkeep (idle lane): for each claimed group where
   ``needs_reconcile(group, interval_s)``, build a
   :class:`PlatformRosterAdapter` over the group's adapter +
   chat ref and call ``reconcile_with_adapter``; backfill a
   newly claimed group the same way plus ``import_ledger`` with
   the legacy ``surface.members(key)`` dict.
5. ``/rminactive [days]``: call ``rminactive(group, days)``
   (dry-run), render with :func:`render_rminactive`, attach
   :func:`declared_actions`.  The confirm button payload
   ``rminactive confirm <token>`` routes to
   ``rminactive(group, days, confirm_token=token, remover=...)``
   where ``remover(group_key, member)`` performs the kick
   (ban+unban) through the existing admin seam.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol

__all__ = [
    "ACTIVITY_KINDS",
    "BotApiLimitedRosterAdapter",
    "CallableRosterAdapter",
    "MemberRegistry",
    "PlatformRosterAdapter",
    "RosterAdapter",
    "RosterFetch",
    "declared_actions",
    "default_registry_path",
    "normalize_name",
    "normalize_phone",
    "render_rminactive",
]

#: Group-activity kinds that count as "the member was here".
ACTIVITY_KINDS = ("message", "reaction", "join", "button")

_ROLES = ("owner", "admin", "member")
_PRESENT = "present"
_DAY_S = 86400.0
_PLAN_TTL_S = 900.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS identities (
    canonical_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    is_bot INTEGER NOT NULL DEFAULT 0,
    account_deleted INTEGER NOT NULL DEFAULT 0,
    phone_hmac TEXT NOT NULL DEFAULT '',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    first_seen_at REAL,
    merged_into TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS identity_surfaces (
    platform TEXT NOT NULL,
    surface_user_id TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    phone_hmac TEXT NOT NULL DEFAULT '',
    first_seen_at REAL,
    last_seen_at REAL,
    PRIMARY KEY (platform, surface_user_id));
CREATE INDEX IF NOT EXISTS idx_surfaces_canonical
    ON identity_surfaces(canonical_id);
CREATE INDEX IF NOT EXISTS idx_surfaces_phone
    ON identity_surfaces(phone_hmac);
CREATE TABLE IF NOT EXISTS memberships (
    group_key TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'present',
    role TEXT NOT NULL DEFAULT 'member',
    is_bot INTEGER NOT NULL DEFAULT 0,
    account_deleted INTEGER NOT NULL DEFAULT 0,
    first_seen_at REAL,
    joined_at REAL,
    joined_basis TEXT NOT NULL DEFAULT '',
    last_group_activity_at REAL,
    last_group_activity_kind TEXT NOT NULL DEFAULT '',
    activity_count INTEGER NOT NULL DEFAULT 0,
    account_last_seen_at REAL,
    account_last_seen_class TEXT NOT NULL DEFAULT '',
    account_last_seen_source TEXT NOT NULL DEFAULT '',
    registered_via TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    username TEXT NOT NULL DEFAULT '',
    left_at REAL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (group_key, canonical_id));
CREATE INDEX IF NOT EXISTS idx_memberships_group
    ON memberships(group_key, status);
CREATE TABLE IF NOT EXISTS groups (
    group_key TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    roster_total INTEGER,
    roster_source TEXT NOT NULL DEFAULT '',
    coverage TEXT NOT NULL DEFAULT 'incomplete',
    coverage_note TEXT NOT NULL DEFAULT '',
    last_reconcile_at REAL,
    last_reconcile_attempt_at REAL,
    last_reconcile_error TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS removal_plans (
    plan_id TEXT PRIMARY KEY,
    group_key TEXT NOT NULL,
    days INTEGER NOT NULL,
    token_hash TEXT NOT NULL,
    candidates_json TEXT NOT NULL,
    flags_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    executed_at REAL,
    actor TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS removal_audit (
    plan_id TEXT NOT NULL,
    group_key TEXT NOT NULL,
    canonical_id TEXT NOT NULL,
    outcome TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT '',
    at REAL NOT NULL,
    PRIMARY KEY (plan_id, canonical_id));
"""


def default_registry_path(data_dir: str | Path | None = None) -> Path:
    """``<data_dir>/member-registry.sqlite3``; default data dir is
    ``$NM_HOME/data`` (``NM_HOME`` read at call time, else
    ``~/.nomorals/data``) — the same home family as
    ``nomorals.core.paths``, resolved locally so this department
    stays import-isolated and standalone."""
    if data_dir is not None:
        base = Path(data_dir).expanduser()
    else:
        home = (os.environ.get("NM_HOME") or "").strip() \
            or "~/.nomorals"
        base = Path(home).expanduser() / "data"
    return base / "member-registry.sqlite3"


def normalize_phone(value: Any) -> str:
    """Digits-only phone (``+1 (555) 010-2030`` -> ``15550102030``;
    a WhatsApp JID ``15550102030@s.whatsapp.net`` likewise).
    ``''`` when nothing phone-like is present.  The result is only
    ever HMAC'd by this module — never stored or rendered."""
    raw = str(value or "").strip()
    if "@" in raw:
        raw = raw.split("@", 1)[0]
    digits = re.sub(r"\D", "", raw)
    return digits if 7 <= len(digits) <= 15 else ""


def normalize_name(value: Any) -> str:
    """Name-variant key: casefolded, accents folded, emoji /
    punctuation / extra space dropped (``Stephanie 🌸`` and
    ``stephanie`` share a key).  Used for aliases and merge
    *candidates* only — never as a sole auto-merge key."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^\w\s]", " ", text.casefold(), flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _ts(value: Any) -> float | None:
    try:
        out = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return out if out > 0 else None


def _label(name: str, username: str) -> str:
    """Group-facing label: display name, else @username, else a
    plain placeholder.  Never a phone, never a numeric id."""
    if name.strip():
        return name.strip()
    if username.strip():
        return "@" + username.strip().lstrip("@")
    return "a member"


@dataclass
class RosterFetch:
    """One roster enumeration attempt's honest result.

    ``available=False`` means the platform surface cannot enumerate
    (Bot API) or the fetch failed — ``rows`` is then meaningless
    and reconcile must not infer leaves.  ``roster_total`` is the
    platform's own member count when it exposes one, else None
    (unknown — never 0).  ``complete`` is True only when ``rows``
    is believed to be the whole roster (not truncated, not a
    known-members-only probe)."""

    available: bool
    rows: list[dict[str, Any]] = field(default_factory=list)
    source: str = ""
    complete: bool = False
    truncated: bool = False
    roster_total: int | None = None
    admin_ids: set[str] = field(default_factory=set)
    owner_ids: set[str] = field(default_factory=set)
    limitation: str = ""
    error: str = ""


class RosterAdapter(Protocol):
    """Periodic-reconcile adapter protocol.  Implementations wrap
    whatever enumeration a surface really offers and label the
    rest unknown; they never fabricate rows."""

    def fetch_roster(self, group_key: str) -> RosterFetch:
        ...


class CallableRosterAdapter:
    """Adapter over a plain callable ``fn(group_key) -> RosterFetch
    | dict | list[rows]`` — the seam tests and simple embedders use."""

    def __init__(self, fn: Callable[[str], Any], *,
                 source: str = "callable roster") -> None:
        self._fn = fn
        self._source = source

    def fetch_roster(self, group_key: str) -> RosterFetch:
        try:
            out = self._fn(group_key)
        except Exception as exc:  # noqa: BLE001 - labelled, not raised
            return RosterFetch(available=False, source=self._source,
                               error=f"roster fetch failed: {exc}",
                               limitation="roster unavailable")
        if isinstance(out, RosterFetch):
            return out
        if isinstance(out, dict):
            return RosterFetch(
                available=bool(out.get("available", out.get("ok", True))),
                rows=list(out.get("rows") or out.get("members") or []),
                source=str(out.get("source") or self._source),
                complete=bool(out.get("complete")),
                truncated=bool(out.get("truncated")),
                roster_total=out.get("roster_total",
                                     out.get("member_count")),
                admin_ids={str(x) for x in out.get("admin_ids") or []},
                owner_ids={str(x) for x in out.get("owner_ids") or []},
                limitation=str(out.get("limitation") or ""),
                error=str(out.get("error") or ""))
        if isinstance(out, (list, tuple)):
            return RosterFetch(available=True, rows=list(out),
                               source=self._source, complete=True,
                               roster_total=len(out))
        return RosterFetch(available=False, source=self._source,
                           error="roster callable returned no roster",
                           limitation="roster unavailable")


class BotApiLimitedRosterAdapter:
    """The honest Bot-API surface: no member list, no last-seen.

    ``fetch_roster`` reports unavailable with the limitation named,
    so coverage stays incomplete and scans say *unknown*.  An
    optional ``probe(user_id) -> row | None`` (getChatMember) can
    refresh *already-known* members via
    :meth:`MemberRegistry.probe_known` — probing can never discover
    a silent member, and the coverage label says exactly that."""

    LIMITATION = ("the Bot API has no member list and no "
                  "last-seen — silent members cannot be "
                  "enumerated on this surface; coverage covers "
                  "registered members only")

    def __init__(self, probe: Callable[[str], Any] | None = None
                 ) -> None:
        self.probe = probe

    def fetch_roster(self, group_key: str) -> RosterFetch:
        return RosterFetch(
            available=False, source="bot API (no member list)",
            complete=False, roster_total=None,
            limitation=self.LIMITATION,
            error="no member-list route on the Bot API surface")


class PlatformRosterAdapter:
    """Adapter over the runtime's existing platform adapters.

    Wraps, in order of truth: ``admin_members_full`` (userbot /
    MTProto participants — deleted flags + last-seen included),
    ``admin_members`` (capped list), ``group_participants``
    (WhatsApp bridge roster with roles).  ``admin_administrators``
    and ``admin_member_count`` garnish roles and the roster total
    when present.  ``chat`` is whatever chat-ref object the adapter
    verbs expect (the runtime's ``ChatRef``); this module never
    imports it.  When no enumeration verb answers, the result is
    unavailable with the Bot-API limitation named — never an
    empty roster dressed as truth."""

    def __init__(self, adapter: Any, chat: Any, *,
                 platform: str = "") -> None:
        self._adapter = adapter
        self._chat = chat
        self._platform = platform

    def fetch_roster(self, group_key: str) -> RosterFetch:
        adapter, chat = self._adapter, self._chat
        admin_ids: set[str] = set()
        owner_ids: set[str] = set()
        fn = getattr(adapter, "admin_administrators", None)
        if callable(fn):
            try:
                out = fn(chat)
            except Exception:  # noqa: BLE001 - garnish path
                out = None
            if isinstance(out, dict) and out.get("ok"):
                for row in out.get("administrators") or []:
                    if not isinstance(row, dict):
                        continue
                    uid = str(row.get("id") or row.get("user_id") or "")
                    if not uid:
                        continue
                    admin_ids.add(uid)
                    if str(row.get("status") or "").lower() in (
                            "creator", "owner"):
                        owner_ids.add(uid)
        total: int | None = None
        fn = getattr(adapter, "admin_member_count", None)
        if callable(fn):
            try:
                out = fn(chat)
            except Exception:  # noqa: BLE001 - garnish path
                out = None
            if isinstance(out, dict) and out.get("ok") \
                    and out.get("count") is not None:
                try:
                    total = int(out["count"])
                except (TypeError, ValueError):
                    total = None
        for verb, source, capped in (
                ("admin_members_full",
                 "the userbot's full member list (MTProto "
                 "participants)", False),
                ("admin_members", "the member list (capped)", True)):
            fn = getattr(adapter, verb, None)
            if not callable(fn):
                continue
            try:
                out = fn(chat) if not capped else fn(chat, limit=500)
            except Exception:  # noqa: BLE001 - degrade a path
                out = None
            if isinstance(out, dict) and out.get("ok"):
                rows = [r for r in out.get("members") or []
                        if isinstance(r, dict)]
                truncated = bool(out.get("truncated")) or (
                    capped and len(rows) >= 500)
                return RosterFetch(
                    available=True, rows=rows, source=source,
                    complete=not truncated, truncated=truncated,
                    roster_total=total if total is not None else (
                        len(rows) if not truncated else None),
                    admin_ids=admin_ids, owner_ids=owner_ids,
                    limitation=("member list truncated — members "
                                "past the cap are unknown"
                                if truncated else ""))
        fn = getattr(adapter, "group_participants", None)
        if callable(fn):
            try:
                parts = fn(chat)
            except Exception:  # noqa: BLE001 - degrade a path
                parts = None
            if parts:
                rows = []
                for entry in parts:
                    if not isinstance(entry, dict):
                        continue
                    jid = str(entry.get("jid") or entry.get("id")
                              or "")
                    if not jid:
                        continue
                    role = str(entry.get("role") or "").lower()
                    if role in ("admin", "superadmin"):
                        admin_ids.add(jid)
                    if role == "superadmin":
                        owner_ids.add(jid)
                    rows.append({
                        "user_id": jid,
                        "name": entry.get("name") or "",
                        "role": role,
                        "phone": entry.get("phone") or (
                            jid if jid.endswith(
                                "@s.whatsapp.net") else ""),
                    })
                if rows:
                    return RosterFetch(
                        available=True, rows=rows,
                        source="the bridge's group roster",
                        complete=True,
                        roster_total=total if total is not None
                        else len(rows),
                        admin_ids=admin_ids, owner_ids=owner_ids,
                        limitation=("WhatsApp exposes no account "
                                    "last-seen to this surface"))
        return RosterFetch(
            available=False,
            source="no member-list route on this surface",
            complete=False, roster_total=total,
            admin_ids=admin_ids, owner_ids=owner_ids,
            limitation=BotApiLimitedRosterAdapter.LIMITATION,
            error="no adapter here can enumerate the roster")


def _row_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    """Normalise one platform row (MTProto / Bot API probe /
    WhatsApp bridge / legacy ledger shapes) to registry fields."""
    user = row.get("user") if isinstance(row.get("user"), Mapping) \
        else {}
    uid = str(row.get("user_id") or row.get("id") or row.get("jid")
              or user.get("id") or "")
    name = str(row.get("name") or row.get("display_name") or "")
    if not name and user:
        name = " ".join(filter(None, [
            str(user.get("first_name") or ""),
            str(user.get("last_name") or "")])).strip()
    if not name:
        name = " ".join(filter(None, [
            str(row.get("first_name") or ""),
            str(row.get("last_name") or "")])).strip()
    username = str(row.get("username") or user.get("username") or "")
    deleted = bool(row.get("deleted") or row.get("account_deleted"))
    if not deleted and name.strip().lower() == "deleted account" \
            and not username.strip() \
            and not str(row.get("last_name")
                        or user.get("last_name") or "").strip():
        deleted = True  # Bot API rendering of a deleted account
    role = str(row.get("role") or row.get("status") or "").lower()
    if role in ("creator", "owner", "superadmin"):
        role = "owner"
    elif role in ("administrator", "admin"):
        role = "admin"
    elif role in ("left", "kicked", "banned", "restricted"):
        pass  # membership status, handled by caller via status
    else:
        role = "member"
    return {
        "user_id": uid,
        "name": name,
        "username": username.lstrip("@"),
        "is_bot": bool(row.get("bot") or row.get("is_bot")
                       or user.get("is_bot")),
        "deleted": deleted,
        "role": role,
        "status": str(row.get("status") or "").lower(),
        "phone": row.get("phone") or "",
        "was_online": _ts(row.get("was_online")
                          or row.get("account_last_seen_at")),
        "status_kind": str(row.get("status_kind")
                           or row.get("account_last_seen_class")
                           or "").lower(),
        "joined_at": _ts(row.get("joined_at") or row.get("joined_ts")
                         or row.get("join_date")),
        "last_activity_at": _ts(row.get("last_activity_at")
                                or row.get("last_seen")),
        "first_seen_at": _ts(row.get("first_seen_at")
                             or row.get("first_seen")),
    }


class MemberRegistry:
    """The member-registry department: registration, reconcile,
    identity, coverage, and the rminactive core.  Thread-safe;
    one instance per process per store path."""

    def __init__(self, data_dir: str | Path | None = None, *,
                 path: str | Path | None = None,
                 clock: Callable[[], float] | None = None) -> None:
        self._path = Path(path).expanduser() if path is not None \
            else default_registry_path(data_dir)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock or time.time
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(self._path),
                                   check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA busy_timeout=5000")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(_SCHEMA)
            row = self._db.execute(
                "SELECT value FROM meta WHERE key='phone_salt'"
            ).fetchone()
            if row is None:
                self._salt = secrets.token_hex(32)
                self._db.execute(
                    "INSERT INTO meta(key, value) VALUES"
                    "('phone_salt', ?)", (self._salt,))
            else:
                self._salt = str(row["value"])
            self._db.commit()

    # -- plumbing ---------------------------------------------------

    @property
    def path(self) -> Path:
        return self._path

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _now(self, at: float | None = None) -> float:
        return float(at) if at is not None else float(self._clock())

    def _phone_hmac(self, phone: Any) -> str:
        digits = normalize_phone(phone)
        if not digits:
            return ""
        return hmac.new(self._salt.encode(), digits.encode(),
                        hashlib.sha256).hexdigest()

    def _ensure_group(self, group_key: str, now: float,
                      title: str = "") -> None:
        self._db.execute(
            "INSERT INTO groups(group_key, title, created_at,"
            " updated_at) VALUES(?,?,?,?)"
            " ON CONFLICT(group_key) DO UPDATE SET"
            " title=CASE WHEN excluded.title<>'' THEN excluded.title"
            " ELSE groups.title END, updated_at=excluded.updated_at",
            (group_key, title, now, now))

    # -- canonical identity ------------------------------------------

    def _resolve_identity(self, *, platform: str, user_id: str,
                          name: str = "", username: str = "",
                          phone: Any = "", is_bot: bool = False,
                          deleted: bool = False,
                          at: float | None = None) -> str:
        """Canonical id for a surface sighting, creating / linking
        as needed.  Strong keys only: (platform, user_id), then
        phone HMAC.  Caller holds the lock; no commit here."""
        now = self._now(at)
        platform = str(platform or "unknown").strip() or "unknown"
        user_id = str(user_id or "").strip()
        phone_h = self._phone_hmac(phone)
        if not phone_h and user_id.endswith("@s.whatsapp.net"):
            # WhatsApp phone JIDs carry the phone in the id itself.
            # LIDs and other platforms' numeric ids are NOT phones
            # and must never hash into the phone keyspace.
            phone_h = self._phone_hmac(user_id)
        canonical = ""
        if user_id:
            row = self._db.execute(
                "SELECT canonical_id FROM identity_surfaces"
                " WHERE platform=? AND surface_user_id=?",
                (platform, user_id)).fetchone()
            if row is not None:
                canonical = str(row["canonical_id"])
        if not canonical and phone_h:
            row = self._db.execute(
                "SELECT canonical_id FROM identity_surfaces"
                " WHERE phone_hmac=? LIMIT 1", (phone_h,)).fetchone()
            if row is None:
                row = self._db.execute(
                    "SELECT canonical_id FROM identities"
                    " WHERE phone_hmac=? AND merged_into=''"
                    " LIMIT 1", (phone_h,)).fetchone()
            if row is not None:
                canonical = str(row["canonical_id"])
        if canonical:
            merged = self._db.execute(
                "SELECT merged_into FROM identities"
                " WHERE canonical_id=?", (canonical,)).fetchone()
            hops = 0
            while merged is not None and merged["merged_into"] \
                    and hops < 16:
                canonical = str(merged["merged_into"])
                merged = self._db.execute(
                    "SELECT merged_into FROM identities"
                    " WHERE canonical_id=?", (canonical,)).fetchone()
                hops += 1
        if not canonical:
            canonical = "m_" + secrets.token_hex(8)
            self._db.execute(
                "INSERT INTO identities(canonical_id, display_name,"
                " username, is_bot, account_deleted, phone_hmac,"
                " aliases_json, first_seen_at, created_at,"
                " updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (canonical, name, username, int(is_bot),
                 int(deleted), phone_h,
                 json.dumps([name] if name else []), now, now, now))
        else:
            row = self._db.execute(
                "SELECT * FROM identities WHERE canonical_id=?",
                (canonical,)).fetchone()
            aliases = json.loads(row["aliases_json"] or "[]")
            if name and name not in aliases:
                aliases.append(name)
            self._db.execute(
                "UPDATE identities SET"
                " display_name=CASE WHEN ?<>'' THEN ?"
                " ELSE display_name END,"
                " username=CASE WHEN ?<>'' THEN ? ELSE username END,"
                " is_bot=MAX(is_bot, ?),"
                " account_deleted=MAX(account_deleted, ?),"
                " phone_hmac=CASE WHEN phone_hmac='' THEN ?"
                " ELSE phone_hmac END,"
                " aliases_json=?,"
                " first_seen_at=MIN(COALESCE(first_seen_at, ?), ?),"
                " updated_at=? WHERE canonical_id=?",
                (name, name, username, username, int(is_bot),
                 int(deleted), phone_h, json.dumps(aliases),
                 now, now, now, canonical))
        if user_id:
            self._db.execute(
                "INSERT INTO identity_surfaces(platform,"
                " surface_user_id, canonical_id, username,"
                " phone_hmac, first_seen_at, last_seen_at)"
                " VALUES(?,?,?,?,?,?,?)"
                " ON CONFLICT(platform, surface_user_id) DO UPDATE"
                " SET canonical_id=excluded.canonical_id,"
                " username=CASE WHEN excluded.username<>''"
                " THEN excluded.username ELSE username END,"
                " phone_hmac=CASE WHEN phone_hmac=''"
                " THEN excluded.phone_hmac ELSE phone_hmac END,"
                " last_seen_at=excluded.last_seen_at",
                (platform, user_id, canonical, username, phone_h,
                 now, now))
        return canonical

    def merge_identities(self, keep: str, drop: str, *,
                         reason: str = "") -> dict[str, Any]:
        """Explicitly merge two canonical identities (the human /
        integrator-confirmed path for name-only matches).  The
        dropped identity's surfaces and memberships move to the
        kept one; activity truth merges by max, first-seen by min."""
        with self._lock:
            now = self._now()
            for cid in (keep, drop):
                if self._db.execute(
                        "SELECT 1 FROM identities"
                        " WHERE canonical_id=?", (cid,)).fetchone() \
                        is None:
                    return {"ok": False,
                            "error": f"unknown identity {cid}"}
            if keep == drop:
                return {"ok": True, "canonical_id": keep,
                        "merged": False}
            self._db.execute(
                "UPDATE identity_surfaces SET canonical_id=?"
                " WHERE canonical_id=?", (keep, drop))
            rows = self._db.execute(
                "SELECT * FROM memberships WHERE canonical_id=?",
                (drop,)).fetchall()
            for row in rows:
                self._db.execute(
                    "INSERT INTO memberships(group_key,"
                    " canonical_id, status, role, is_bot,"
                    " account_deleted, first_seen_at, joined_at,"
                    " joined_basis, last_group_activity_at,"
                    " last_group_activity_kind, activity_count,"
                    " account_last_seen_at,"
                    " account_last_seen_class,"
                    " account_last_seen_source, registered_via,"
                    " display_name, username, left_at, updated_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
                    " ON CONFLICT(group_key, canonical_id)"
                    " DO UPDATE SET"
                    " status=CASE WHEN excluded.status='present'"
                    " THEN 'present' ELSE memberships.status END,"
                    " first_seen_at=MIN(COALESCE("
                    "memberships.first_seen_at, excluded.first_seen_at),"
                    " COALESCE(excluded.first_seen_at,"
                    " memberships.first_seen_at)),"
                    " joined_at=COALESCE(memberships.joined_at,"
                    " excluded.joined_at),"
                    " last_group_activity_at=CASE WHEN"
                    " memberships.last_group_activity_at IS NULL"
                    " THEN excluded.last_group_activity_at WHEN"
                    " excluded.last_group_activity_at IS NULL THEN"
                    " memberships.last_group_activity_at ELSE"
                    " MAX(memberships.last_group_activity_at,"
                    " excluded.last_group_activity_at) END,"
                    " activity_count=memberships.activity_count"
                    "+excluded.activity_count,"
                    " account_last_seen_at=CASE WHEN"
                    " memberships.account_last_seen_at IS NULL"
                    " THEN excluded.account_last_seen_at WHEN"
                    " excluded.account_last_seen_at IS NULL THEN"
                    " memberships.account_last_seen_at ELSE"
                    " MAX(memberships.account_last_seen_at,"
                    " excluded.account_last_seen_at) END,"
                    " updated_at=excluded.updated_at",
                    (row["group_key"], keep, row["status"],
                     row["role"], row["is_bot"],
                     row["account_deleted"], row["first_seen_at"],
                     row["joined_at"], row["joined_basis"],
                     row["last_group_activity_at"],
                     row["last_group_activity_kind"],
                     row["activity_count"],
                     row["account_last_seen_at"],
                     row["account_last_seen_class"],
                     row["account_last_seen_source"],
                     row["registered_via"], row["display_name"],
                     row["username"], row["left_at"], now))
            self._db.execute(
                "DELETE FROM memberships WHERE canonical_id=?",
                (drop,))
            keep_row = self._db.execute(
                "SELECT aliases_json FROM identities"
                " WHERE canonical_id=?", (keep,)).fetchone()
            drop_row = self._db.execute(
                "SELECT aliases_json, display_name FROM identities"
                " WHERE canonical_id=?", (drop,)).fetchone()
            aliases = json.loads(keep_row["aliases_json"] or "[]")
            for alias in json.loads(drop_row["aliases_json"]
                                    or "[]") + \
                    [drop_row["display_name"]]:
                if alias and alias not in aliases:
                    aliases.append(alias)
            self._db.execute(
                "UPDATE identities SET aliases_json=?, updated_at=?"
                " WHERE canonical_id=?",
                (json.dumps(aliases), now, keep))
            self._db.execute(
                "UPDATE identities SET merged_into=?, updated_at=?"
                " WHERE canonical_id=?", (keep, now, drop))
            self._db.commit()
            return {"ok": True, "canonical_id": keep,
                    "merged": True, "reason": reason}

    def merge_candidates(self, group_key: str) -> list[dict[str, Any]]:
        """Possible same-person pairs in a group by normalised
        name variant — reported, never auto-merged."""
        members = self.members(group_key, include_left=True)
        by_key: dict[str, list[dict[str, Any]]] = {}
        for member in members:
            for alias in [member["name"], *member["aliases"]]:
                key = normalize_name(alias)
                if key:
                    by_key.setdefault(key, []).append(member)
        out, seen = [], set()
        for key, group in by_key.items():
            ids = sorted({m["canonical_id"] for m in group})
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    if (a, b) not in seen:
                        seen.add((a, b))
                        out.append({"a": a, "b": b,
                                    "name_key": key,
                                    "basis": "normalised name "
                                             "variant only — "
                                             "confirm before "
                                             "merging"})
        return out

    # -- registration -------------------------------------------------

    def _upsert_membership(self, group_key: str, canonical: str,
                           fields: dict[str, Any], *, via: str,
                           now: float, present: bool = True,
                           activity_kind: str = "",
                           activity_at: float | None = None,
                           first_seen_at: float | None = None,
                           ) -> None:
        """Caller holds lock; no commit."""
        self._ensure_group(group_key, now)
        row = self._db.execute(
            "SELECT * FROM memberships WHERE group_key=?"
            " AND canonical_id=?", (group_key, canonical)).fetchone()
        joined = fields.get("joined_at")
        joined_basis = "platform" if joined else ""
        if via == "join" and not joined:
            joined, joined_basis = now, "join event"
        first_seen = first_seen_at or fields.get("first_seen_at") \
            or now
        last_act = activity_at or fields.get("last_activity_at")
        act_kind = activity_kind or (
            "message" if fields.get("last_activity_at") else "")
        was_online = fields.get("was_online")
        status_kind = fields.get("status_kind") or ""
        if row is None:
            self._db.execute(
                "INSERT INTO memberships(group_key, canonical_id,"
                " status, role, is_bot, account_deleted,"
                " first_seen_at, joined_at, joined_basis,"
                " last_group_activity_at, last_group_activity_kind,"
                " activity_count, account_last_seen_at,"
                " account_last_seen_class,"
                " account_last_seen_source, registered_via,"
                " display_name, username, left_at, updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (group_key, canonical,
                 _PRESENT if present else "left",
                 fields.get("role") or "member",
                 int(bool(fields.get("is_bot"))),
                 int(bool(fields.get("deleted"))),
                 first_seen, joined, joined_basis,
                 last_act, act_kind, 1 if last_act else 0,
                 was_online, status_kind,
                 "platform" if (was_online or status_kind) else "",
                 via, fields.get("name") or "",
                 fields.get("username") or "",
                 None if present else now, now))
            return
        new_status = _PRESENT if present else row["status"]
        left_at = None if present else row["left_at"]
        keep_act = row["last_group_activity_at"]
        keep_kind = row["last_group_activity_kind"]
        count = int(row["activity_count"] or 0)
        if last_act and (not keep_act or last_act >= keep_act):
            keep_act, keep_kind = last_act, act_kind or keep_kind
            count += 1
        keep_online = row["account_last_seen_at"]
        if was_online and (not keep_online
                           or was_online > keep_online):
            keep_online = was_online
        self._db.execute(
            "UPDATE memberships SET status=?,"
            " role=CASE WHEN ?<>'member' THEN ? ELSE role END,"
            " is_bot=MAX(is_bot, ?),"
            " account_deleted=MAX(account_deleted, ?),"
            " first_seen_at=MIN(COALESCE(first_seen_at, ?), ?),"
            " joined_at=COALESCE(joined_at, ?),"
            " joined_basis=CASE WHEN joined_basis=''"
            " THEN ? ELSE joined_basis END,"
            " last_group_activity_at=?,"
            " last_group_activity_kind=?, activity_count=?,"
            " account_last_seen_at=?,"
            " account_last_seen_class=CASE WHEN ?<>'' THEN ?"
            " ELSE account_last_seen_class END,"
            " account_last_seen_source=CASE WHEN ?<>''"
            " THEN 'platform' ELSE account_last_seen_source END,"
            " display_name=CASE WHEN ?<>'' THEN ?"
            " ELSE display_name END,"
            " username=CASE WHEN ?<>'' THEN ? ELSE username END,"
            " left_at=?, updated_at=?"
            " WHERE group_key=? AND canonical_id=?",
            (new_status, fields.get("role") or "member",
             fields.get("role") or "member",
             int(bool(fields.get("is_bot"))),
             int(bool(fields.get("deleted"))),
             first_seen, first_seen, joined, joined_basis,
             keep_act, keep_kind, count, keep_online,
             status_kind, status_kind,
             "x" if (was_online or status_kind) else "",
             fields.get("name") or "", fields.get("name") or "",
             fields.get("username") or "",
             fields.get("username") or "",
             left_at, now, group_key, canonical))

    def register_member(self, group_key: str, *, platform: str,
                        user_id: str, name: str = "",
                        username: str = "", phone: Any = "",
                        role: str = "member", is_bot: bool = False,
                        deleted: bool = False, via: str = "manual",
                        joined_at: float | None = None,
                        first_seen_at: float | None = None,
                        account_last_seen_at: float | None = None,
                        account_last_seen_class: str = "",
                        at: float | None = None) -> dict[str, Any]:
        """Register (or refresh) one member — the backfill /
        manual path.  Returns the member record."""
        now = self._now(at)
        fields = {"name": name, "username": username,
                  "role": role if role in _ROLES else "member",
                  "is_bot": is_bot, "deleted": deleted,
                  "joined_at": _ts(joined_at),
                  "first_seen_at": _ts(first_seen_at),
                  "was_online": _ts(account_last_seen_at),
                  "status_kind": account_last_seen_class.lower()}
        with self._lock:
            canonical = self._resolve_identity(
                platform=platform, user_id=user_id, name=name,
                username=username, phone=phone, is_bot=is_bot,
                deleted=deleted, at=now)
            self._upsert_membership(group_key, canonical, fields,
                                    via=via, now=now,
                                    first_seen_at=_ts(first_seen_at))
            self._db.commit()
        return self.member(group_key, canonical) or {}

    def observe_join(self, group_key: str, *, platform: str,
                     user_id: str, name: str = "", username: str = "",
                     phone: Any = "", is_bot: bool = False,
                     at: float | None = None) -> dict[str, Any]:
        """A join / service event: registers the member immediately
        (before they ever text) and counts the join itself as
        group activity."""
        now = self._now(at)
        with self._lock:
            canonical = self._resolve_identity(
                platform=platform, user_id=user_id, name=name,
                username=username, phone=phone, is_bot=is_bot,
                at=now)
            self._upsert_membership(
                group_key, canonical,
                {"name": name, "username": username,
                 "role": "member", "is_bot": is_bot,
                 "deleted": False, "joined_at": now,
                 "first_seen_at": now},
                via="join", now=now, activity_kind="join",
                activity_at=now)
            self._db.commit()
        return self.member(group_key, canonical) or {}

    def observe_leave(self, group_key: str, *, platform: str,
                      user_id: str, name: str = "",
                      username: str = "", phone: Any = "",
                      kicked: bool = False, banned: bool = False,
                      at: float | None = None) -> dict[str, Any]:
        """Leave / kicked / banned service event.  The record is
        kept (history, rejoin dedupe) with its status labelled."""
        now = self._now(at)
        status = "banned" if banned else "kicked" if kicked \
            else "left"
        with self._lock:
            canonical = self._resolve_identity(
                platform=platform, user_id=user_id, name=name,
                username=username, phone=phone, at=now)
            self._ensure_group(group_key, now)
            row = self._db.execute(
                "SELECT 1 FROM memberships WHERE group_key=?"
                " AND canonical_id=?",
                (group_key, canonical)).fetchone()
            if row is None:
                self._upsert_membership(
                    group_key, canonical,
                    {"name": name, "username": username,
                     "role": "member", "is_bot": False,
                     "deleted": False},
                    via="leave", now=now, present=False)
            self._db.execute(
                "UPDATE memberships SET status=?, left_at=?,"
                " updated_at=? WHERE group_key=? AND canonical_id=?",
                (status, now, now, group_key, canonical))
            self._db.commit()
        return self.member(group_key, canonical) or {}

    def observe_activity(self, group_key: str, *, platform: str,
                         user_id: str, kind: str = "message",
                         name: str = "", username: str = "",
                         phone: Any = "", is_bot: bool = False,
                         at: float | None = None) -> dict[str, Any]:
        """Message / reaction / button activity: register-or-touch.
        This is the speaker path — necessary, never sufficient."""
        if kind not in ACTIVITY_KINDS:
            kind = "message"
        now = self._now(at)
        with self._lock:
            canonical = self._resolve_identity(
                platform=platform, user_id=user_id, name=name,
                username=username, phone=phone, is_bot=is_bot,
                at=now)
            self._upsert_membership(
                group_key, canonical,
                {"name": name, "username": username,
                 "role": "member", "is_bot": is_bot,
                 "deleted": False},
                via="activity", now=now, activity_kind=kind,
                activity_at=now)
            self._db.commit()
        return self.member(group_key, canonical) or {}

    def observe_service_event(self, group_key: str, event: Mapping[str, Any],
                              *, platform: str = "",
                              at: float | None = None) -> list[dict[str, Any]]:
        """Generic service-event intake.  Accepts the shapes the
        surfaces emit: ``{type: join|left|kicked|banned|...,
        members: [row...]}``, Bot-API-ish
        ``new_chat_members`` / ``left_chat_member``, and
        ``chat_member`` status transitions.  Unknown types are
        ignored (returned empty), never guessed."""
        now = self._now(at)
        plat = platform or str(event.get("platform") or "")
        etype = str(event.get("type") or event.get("kind")
                    or "").lower()
        out: list[dict[str, Any]] = []

        def _rows(key: str) -> list[Mapping[str, Any]]:
            value = event.get(key)
            if isinstance(value, Mapping):
                return [value]
            if isinstance(value, (list, tuple)):
                return [r for r in value if isinstance(r, Mapping)]
            return []

        join_rows = _rows("new_chat_members") or (
            _rows("members") if etype in (
                "join", "joined", "new_chat_members",
                "chat_member_joined") else [])
        left_rows = _rows("left_chat_member") or (
            _rows("members") if etype in (
                "left", "leave", "kicked", "banned",
                "left_chat_member") else [])
        for row in join_rows:
            f = _row_fields(row)
            if f["user_id"]:
                out.append(self.observe_join(
                    group_key, platform=plat, user_id=f["user_id"],
                    name=f["name"], username=f["username"],
                    phone=f["phone"], is_bot=f["is_bot"], at=now))
        for row in left_rows:
            f = _row_fields(row)
            if f["user_id"]:
                out.append(self.observe_leave(
                    group_key, platform=plat, user_id=f["user_id"],
                    name=f["name"], username=f["username"],
                    phone=f["phone"], kicked=etype == "kicked",
                    banned=etype == "banned", at=now))
        transition = event.get("chat_member")
        if isinstance(transition, Mapping):
            new = transition.get("new_chat_member") or {}
            user = new.get("user") if isinstance(new, Mapping) \
                else {}
            status = str((new or {}).get("status") or "").lower()
            uid = str((user or {}).get("id") or "")
            if uid and status in ("member", "administrator",
                                  "creator", "restricted"):
                out.append(self.observe_join(
                    group_key, platform=plat, user_id=uid,
                    name=" ".join(filter(None, [
                        str((user or {}).get("first_name") or ""),
                        str((user or {}).get("last_name")
                            or "")])).strip(),
                    username=str((user or {}).get("username")
                                 or ""),
                    is_bot=bool((user or {}).get("is_bot")),
                    at=now))
            elif uid and status in ("left", "kicked", "banned"):
                out.append(self.observe_leave(
                    group_key, platform=plat, user_id=uid,
                    kicked=status in ("kicked", "banned"),
                    banned=status == "banned", at=now))
        return out

    # -- roster reconcile / backfill ----------------------------------

    def reconcile_roster(self, group_key: str, fetch: RosterFetch,
                         *, platform: str = "",
                         at: float | None = None) -> dict[str, Any]:
        """Fold one roster enumeration into the registry.

        Present rows register/refresh (silent members included —
        this is the whole point).  Leaves are inferred **only**
        from a complete enumeration: absence from a truncated or
        known-only list proves nothing.  An unavailable fetch
        records the attempt + limitation and changes no member."""
        now = self._now(at)
        plat = platform or group_key.split(":", 1)[0] or "unknown"
        with self._lock:
            self._ensure_group(group_key, now)
            if not fetch.available:
                prior = self._db.execute(
                    "SELECT coverage, last_reconcile_at FROM groups"
                    " WHERE group_key=?", (group_key,)).fetchone()
                keep = prior is not None and \
                    prior["last_reconcile_at"] and \
                    prior["coverage"] in ("complete", "partial")
                if keep:
                    # A transient failure does not un-know a
                    # roster already enumerated; record the
                    # attempt, keep the labelled coverage.
                    self._db.execute(
                        "UPDATE groups SET"
                        " last_reconcile_attempt_at=?,"
                        " last_reconcile_error=?, updated_at=?"
                        " WHERE group_key=?",
                        (now, fetch.error or fetch.limitation,
                         now, group_key))
                else:
                    self._db.execute(
                        "UPDATE groups SET coverage='incomplete',"
                        " coverage_note=?, roster_source=?,"
                        " roster_total=COALESCE(?, roster_total),"
                        " last_reconcile_attempt_at=?,"
                        " last_reconcile_error=?, updated_at=?"
                        " WHERE group_key=?",
                        (fetch.limitation or fetch.error
                         or "roster unavailable",
                         fetch.source or "unavailable",
                         fetch.roster_total, now,
                         fetch.error or fetch.limitation, now,
                         group_key))
                self._db.commit()
                return {"ok": False, "group_key": group_key,
                        "available": False,
                        "error": fetch.error,
                        "limitation": fetch.limitation,
                        "coverage": self.coverage(group_key)}
            seen: set[str] = set()
            added = refreshed = 0
            for raw in fetch.rows:
                if not isinstance(raw, Mapping):
                    continue
                f = _row_fields(raw)
                if not f["user_id"]:
                    continue
                if f["user_id"] in fetch.owner_ids:
                    f["role"] = "owner"
                elif f["user_id"] in fetch.admin_ids \
                        and f["role"] == "member":
                    f["role"] = "admin"
                canonical = self._resolve_identity(
                    platform=plat, user_id=f["user_id"],
                    name=f["name"], username=f["username"],
                    phone=f["phone"], is_bot=f["is_bot"],
                    deleted=f["deleted"], at=now)
                existed = self._db.execute(
                    "SELECT status FROM memberships"
                    " WHERE group_key=? AND canonical_id=?",
                    (group_key, canonical)).fetchone()
                if f["status"] in ("left", "kicked", "banned"):
                    self._upsert_membership(
                        group_key, canonical, f, via="reconcile",
                        now=now, present=False)
                    self._db.execute(
                        "UPDATE memberships SET status=?,"
                        " left_at=COALESCE(left_at, ?),"
                        " updated_at=? WHERE group_key=?"
                        " AND canonical_id=?",
                        (f["status"], now, now, group_key,
                         canonical))
                else:
                    self._upsert_membership(
                        group_key, canonical, f, via="reconcile",
                        now=now)
                    seen.add(canonical)
                if fetch.admin_ids or fetch.owner_ids or \
                        str(raw.get("role") or raw.get("status")
                            or "").lower() in (
                            "creator", "owner", "superadmin",
                            "administrator", "admin", "member"):
                    # The enumeration knows roles: demotion is
                    # truth too, not only promotion.
                    self._db.execute(
                        "UPDATE memberships SET role=?"
                        " WHERE group_key=? AND canonical_id=?",
                        (f["role"], group_key, canonical))
                if existed is None:
                    added += 1
                else:
                    refreshed += 1
            left_inferred = 0
            if fetch.complete and not fetch.truncated:
                present = self._db.execute(
                    "SELECT canonical_id FROM memberships"
                    " WHERE group_key=? AND status='present'",
                    (group_key,)).fetchall()
                for row in present:
                    if row["canonical_id"] not in seen:
                        self._db.execute(
                            "UPDATE memberships SET status='left',"
                            " left_at=?, updated_at=?"
                            " WHERE group_key=? AND canonical_id=?",
                            (now, now, group_key,
                             row["canonical_id"]))
                        left_inferred += 1
            coverage = "complete" if (fetch.complete
                                      and not fetch.truncated) \
                else "partial"
            note = fetch.limitation or (
                "" if coverage == "complete" else
                "roster enumeration was partial — members past "
                "it are unknown")
            self._db.execute(
                "UPDATE groups SET coverage=?, coverage_note=?,"
                " roster_source=?, roster_total=?,"
                " last_reconcile_at=?,"
                " last_reconcile_attempt_at=?,"
                " last_reconcile_error='', updated_at=?"
                " WHERE group_key=?",
                (coverage, note, fetch.source, fetch.roster_total,
                 now, now, now, group_key))
            self._db.commit()
            return {"ok": True, "group_key": group_key,
                    "available": True, "source": fetch.source,
                    "added": added, "refreshed": refreshed,
                    "left_inferred": left_inferred,
                    "coverage": self.coverage(group_key)}

    def reconcile_with_adapter(self, group_key: str,
                               adapter: RosterAdapter, *,
                               platform: str = "",
                               at: float | None = None
                               ) -> dict[str, Any]:
        """Fetch via the adapter protocol, then reconcile.  A
        raising adapter degrades to a labelled unavailable fetch,
        never an exception into the upkeep lane."""
        try:
            fetch = adapter.fetch_roster(group_key)
        except Exception as exc:  # noqa: BLE001 - labelled
            fetch = RosterFetch(
                available=False, source="roster adapter",
                error=f"roster fetch failed: {exc}",
                limitation="roster unavailable")
        return self.reconcile_roster(group_key, fetch,
                                     platform=platform, at=at)

    def backfill_group(self, group_key: str, *,
                       adapter: RosterAdapter | None = None,
                       rows: Iterable[Mapping[str, Any]] | None = None,
                       ledger: Mapping[str, Mapping[str, Any]]
                       | None = None,
                       platform: str = "",
                       at: float | None = None) -> dict[str, Any]:
        """Backfill an existing group from every source at hand:
        roster enumeration (silent members), explicit rows, and
        the legacy speaker ledger (activity history).  Each source
        is labelled in the result; a missing roster leaves coverage
        incomplete, it does not block the rest."""
        result: dict[str, Any] = {"group_key": group_key,
                                  "sources": []}
        if rows is not None:
            rec = self.reconcile_roster(
                group_key,
                RosterFetch(available=True, rows=list(rows),
                            source="backfill rows", complete=False,
                            limitation="backfill rows — roster "
                                       "completeness unknown"),
                platform=platform, at=at)
            result["rows"] = rec
            result["sources"].append("rows")
        if ledger is not None:
            result["ledger"] = self.import_ledger(
                group_key, ledger, platform=platform, at=at)
            result["sources"].append("ledger")
        if adapter is not None:
            rec = self.reconcile_with_adapter(
                group_key, adapter, platform=platform, at=at)
            result["roster"] = rec
            result["sources"].append(
                "roster" if rec.get("available")
                else "roster-unavailable")
        result["coverage"] = self.coverage(group_key)
        return result

    def import_ledger(self, group_key: str,
                      ledger: Mapping[str, Mapping[str, Any]],
                      *, platform: str = "",
                      at: float | None = None) -> dict[str, Any]:
        """Import the legacy speaker ledger (``surface.members``
        shape: ``{user_id: {name, username, is_bot, last_seen,
        joined_ts, first_seen, left_ts, message_count}}``).
        Activity history lands; nobody is invented — speakers only,
        which is exactly why roster reconcile must run beside it."""
        now = self._now(at)
        plat = platform or group_key.split(":", 1)[0] or "unknown"
        imported = 0
        with self._lock:
            for uid, led in (ledger or {}).items():
                if not isinstance(led, Mapping) or not str(uid):
                    continue
                f = _row_fields({**led, "user_id": str(uid)})
                canonical = self._resolve_identity(
                    platform=plat, user_id=str(uid), name=f["name"],
                    username=f["username"], phone=f["phone"],
                    is_bot=f["is_bot"], deleted=f["deleted"],
                    at=now)
                left_ts = _ts(led.get("left_ts"))
                self._upsert_membership(
                    group_key, canonical, f, via="ledger-import",
                    now=now, present=left_ts is None,
                    first_seen_at=f["first_seen_at"])
                if left_ts is not None:
                    self._db.execute(
                        "UPDATE memberships SET status='left',"
                        " left_at=?, updated_at=? WHERE group_key=?"
                        " AND canonical_id=?",
                        (left_ts, now, group_key, canonical))
                count = led.get("message_count")
                if isinstance(count, (int, float)) and count > 0:
                    self._db.execute(
                        "UPDATE memberships SET activity_count="
                        "MAX(activity_count, ?) WHERE group_key=?"
                        " AND canonical_id=?",
                        (int(count), group_key, canonical))
                imported += 1
            self._db.commit()
        return {"ok": True, "imported": imported,
                "source": "legacy speaker ledger"}

    def probe_known(self, group_key: str,
                    probe: Callable[[str], Any], *,
                    platform: str = "",
                    at: float | None = None) -> dict[str, Any]:
        """Bot-API path: refresh already-known members one by one
        (getChatMember).  Discovers nobody new; coverage stays
        incomplete and says so."""
        now = self._now(at)
        plat = platform or group_key.split(":", 1)[0] or "unknown"
        known = self.members(group_key)
        probed = left = 0
        for member in known:
            surface_ids = [s["surface_user_id"]
                           for s in member["surfaces"]
                           if s["platform"] == plat] or \
                [s["surface_user_id"] for s in member["surfaces"]]
            if not surface_ids:
                continue
            try:
                out = probe(surface_ids[0])
            except Exception:  # noqa: BLE001 - unprobed, labelled
                out = None
            if not isinstance(out, Mapping):
                continue
            probed += 1
            f = _row_fields({**out, "user_id": surface_ids[0]})
            if f["status"] in ("left", "kicked", "banned"):
                self.observe_leave(
                    group_key, platform=plat,
                    user_id=surface_ids[0],
                    kicked=f["status"] != "left",
                    banned=f["status"] == "banned", at=now)
                left += 1
            else:
                with self._lock:
                    self._upsert_membership(
                        group_key, member["canonical_id"], f,
                        via="probe", now=now)
                    self._db.commit()
        with self._lock:
            self._ensure_group(group_key, now)
            self._db.execute(
                "UPDATE groups SET"
                " coverage=CASE WHEN coverage='complete'"
                " THEN coverage ELSE 'incomplete' END,"
                " coverage_note=CASE WHEN coverage='complete'"
                " THEN coverage_note ELSE ? END,"
                " roster_source=CASE WHEN coverage='complete'"
                " THEN roster_source ELSE ? END,"
                " last_reconcile_attempt_at=?, updated_at=?"
                " WHERE group_key=?",
                (BotApiLimitedRosterAdapter.LIMITATION,
                 "known-member probes (Bot API)", now, now,
                 group_key))
            self._db.commit()
        return {"ok": True, "probed": probed, "left": left,
                "coverage": self.coverage(group_key)}

    # -- reads ----------------------------------------------------------

    def _member_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        surfaces = self._db.execute(
            "SELECT platform, surface_user_id, username"
            " FROM identity_surfaces WHERE canonical_id=?"
            " ORDER BY platform, surface_user_id",
            (row["canonical_id"],)).fetchall()
        last_act = row["last_group_activity_at"]
        account_seen = row["account_last_seen_at"]
        account_class = row["account_last_seen_class"] or ""
        return {
            "canonical_id": row["canonical_id"],
            "group_key": row["group_key"],
            # Per-group snapshot first: a name seen in another
            # tenant's group never renders in this one.
            "label": _label(row["m_display_name"]
                            or row["display_name"] or "",
                            row["m_username"]
                            or row["username"] or ""),
            "name": row["m_display_name"]
                    or row["display_name"] or "",
            "username": row["m_username"]
                        or row["username"] or "",
            "aliases": json.loads(row["aliases_json"] or "[]"),
            "status": row["status"],
            "role": row["role"],
            "is_bot": bool(row["is_bot"] or row["ident_bot"]),
            "account_deleted": bool(row["account_deleted"]
                                    or row["ident_deleted"]),
            "first_seen_at": row["first_seen_at"],
            "joined_at": row["joined_at"],
            "joined_basis": row["joined_basis"] or "",
            "joined_unknown_reason": (
                "" if row["joined_at"] else
                "join time unknown — registered by "
                f"{row['registered_via'] or 'observation'}, the "
                "platform gave no join date"),
            "last_group_activity_at": last_act,
            "last_group_activity_kind":
                row["last_group_activity_kind"] or "",
            "last_group_activity_unknown_reason": (
                "" if last_act else
                "no group activity observed — silent since "
                "registration"),
            "activity_count": int(row["activity_count"] or 0),
            "silent_never_texted": last_act is None,
            "account_last_seen_at": account_seen,
            "account_last_seen_class": account_class,
            "account_last_seen_unknown_reason": (
                "" if (account_seen or account_class) else
                "account last-seen unknown — this platform "
                "surface does not expose it"),
            "registered_via": row["registered_via"] or "",
            "left_at": row["left_at"],
            "surfaces": [{"platform": s["platform"],
                          "surface_user_id": s["surface_user_id"],
                          "username": s["username"] or ""}
                         for s in surfaces],
        }

    _MEMBER_SQL = (
        "SELECT m.*, m.display_name AS m_display_name,"
        " m.username AS m_username,"
        " i.display_name, i.username, i.aliases_json,"
        " i.is_bot AS ident_bot,"
        " i.account_deleted AS ident_deleted"
        " FROM memberships m JOIN identities i"
        " ON i.canonical_id = m.canonical_id")

    def member(self, group_key: str,
               canonical_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                self._MEMBER_SQL + " WHERE m.group_key=?"
                " AND m.canonical_id=?",
                (group_key, canonical_id)).fetchone()
            return self._member_dict(row) if row else None

    def find_member(self, group_key: str, *, platform: str,
                    user_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT canonical_id FROM identity_surfaces"
                " WHERE platform=? AND surface_user_id=?",
                (platform, str(user_id))).fetchone()
            if row is None:
                return None
            return self.member(group_key, str(row["canonical_id"]))

    def members(self, group_key: str, *,
                include_left: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            sql = self._MEMBER_SQL + " WHERE m.group_key=?"
            if not include_left:
                sql += " AND m.status='present'"
            rows = self._db.execute(
                sql + " ORDER BY m.display_name, i.display_name, m.canonical_id",
                (group_key,)).fetchall()
            return [self._member_dict(r) for r in rows]

    def coverage(self, group_key: str) -> dict[str, Any]:
        """Known X of roster Y, with Y unknown-labelled when the
        platform never gave a total.  ``unknown_count`` is None
        (labelled) rather than 0 whenever completeness is unproven."""
        with self._lock:
            known = self._db.execute(
                "SELECT COUNT(*) AS n FROM memberships"
                " WHERE group_key=? AND status='present'",
                (group_key,)).fetchone()["n"]
            group = self._db.execute(
                "SELECT * FROM groups WHERE group_key=?",
                (group_key,)).fetchone()
            if group is None:
                return {"group_key": group_key, "known": 0,
                        "roster_total": None,
                        "roster_total_unknown": True,
                        "unknown_count": None,
                        "unknown_label": "unknown — group never "
                                         "reconciled",
                        "complete": False, "coverage": "incomplete",
                        "source": "",
                        "note": "group never reconciled — roster "
                                "unknown",
                        "last_reconcile_at": None}
            total = group["roster_total"]
            complete = group["coverage"] == "complete"
            if total is not None:
                unknown: int | None = max(0, int(total) - int(known))
                unknown_label = (f"{unknown} member(s) on the "
                                 "roster are not registered"
                                 if unknown else
                                 "every roster member is "
                                 "registered")
            elif complete:
                unknown = 0
                unknown_label = "every roster member is registered"
            else:
                unknown = None
                unknown_label = ("unknown — the platform gave no "
                                 "roster total on this surface")
            return {
                "group_key": group_key,
                "known": int(known),
                "roster_total": int(total) if total is not None
                else None,
                "roster_total_unknown": total is None,
                "unknown_count": unknown,
                "unknown_label": unknown_label,
                "complete": complete and not unknown,
                "coverage": group["coverage"],
                "source": group["roster_source"] or "",
                "note": group["coverage_note"] or "",
                "last_reconcile_at": group["last_reconcile_at"],
                "last_reconcile_attempt_at":
                    group["last_reconcile_attempt_at"],
                "last_reconcile_error":
                    group["last_reconcile_error"] or "",
            }

    def needs_reconcile(self, group_key: str, interval_s: float, *,
                        at: float | None = None) -> bool:
        """Periodic-reconcile due check for the upkeep lane."""
        now = self._now(at)
        with self._lock:
            row = self._db.execute(
                "SELECT last_reconcile_at,"
                " last_reconcile_attempt_at FROM groups"
                " WHERE group_key=?", (group_key,)).fetchone()
            if row is None:
                return True
            last = max(float(row["last_reconcile_at"] or 0),
                       float(row["last_reconcile_attempt_at"]
                             or 0))
            if not last:
                return True
            return now - last >= max(0.0, float(interval_s))

    def groups(self) -> list[str]:
        with self._lock:
            return [str(r["group_key"]) for r in self._db.execute(
                "SELECT group_key FROM groups ORDER BY group_key")]

    def doctor(self) -> dict[str, Any]:
        """Department health: per-group coverage + unknown counts,
        audit totals.  Unknowns are counted and named, not hidden."""
        with self._lock:
            audit = {str(r["outcome"]): int(r["n"]) for r in
                     self._db.execute(
                         "SELECT outcome, COUNT(*) AS n"
                         " FROM removal_audit GROUP BY outcome")}
            return {
                "ok": True,
                "store": str(self._path),
                "groups": {g: self.coverage(g)
                           for g in self.groups()},
                "identities": int(self._db.execute(
                    "SELECT COUNT(*) AS n FROM identities"
                    " WHERE merged_into=''").fetchone()["n"]),
                "removal_audit": audit,
            }

    # -- rminactive -----------------------------------------------------

    def _classify_inactive(self, member: dict[str, Any], *,
                           days: int, now: float,
                           include_admins: bool,
                           include_bots: bool,
                           include_owner: bool,
                           include_deleted: bool,
                           self_ids: set[str]) -> tuple[str, dict[str, Any]]:
        """(bucket, evidence) — candidate / deleted / unknown /
        exempt / active.  Evidence always carries its basis; a
        member is a candidate only on positive evidence of silence
        past the window, never on missing data."""
        window_s = days * _DAY_S
        surface_ids = {s["surface_user_id"]
                       for s in member["surfaces"]}
        evidence: dict[str, Any] = {
            "canonical_id": member["canonical_id"],
            "label": member["label"],
            "name": member["name"],
            "username": member["username"],
            "role": member["role"],
            "is_bot": member["is_bot"],
            "account_deleted": member["account_deleted"],
            "silent_never_texted": member["silent_never_texted"],
            "first_seen_at": member["first_seen_at"],
            "joined_at": member["joined_at"],
            "last_group_activity_at":
                member["last_group_activity_at"],
            "last_group_activity_kind":
                member["last_group_activity_kind"],
            "account_last_seen_at": member["account_last_seen_at"],
            "account_last_seen_class":
                member["account_last_seen_class"],
            "surfaces": member["surfaces"],
        }
        if member["canonical_id"] in self_ids or surface_ids & self_ids:
            evidence["reason"] = "Devon's own account — always exempt"
            return "exempt", evidence
        if member["account_deleted"] and not include_deleted:
            evidence["reason"] = ("account deleted — listed "
                                  "separately, not an inactivity "
                                  "removal unless explicitly "
                                  "included")
            return "deleted", evidence
        if member["account_deleted"] and include_deleted:
            evidence["basis"] = ("account deleted (explicitly "
                                 "included)")
            evidence["last_activity_at"] = None
            evidence["days_inactive"] = None
            return "candidate", evidence
        if member["role"] == "owner" and not include_owner:
            evidence["reason"] = "group owner — exempt"
            return "exempt", evidence
        if member["role"] == "admin" and not include_admins:
            evidence["reason"] = "group admin — exempt"
            return "exempt", evidence
        if member["is_bot"] and not include_bots \
                and not member["account_deleted"]:
            evidence["reason"] = ("bot — exempt from the "
                                  "inactivity sweep (quiet by "
                                  "design)")
            return "exempt", evidence
        # Activity evidence, latest signal wins.  Group activity is
        # group truth; account last-seen is account truth; joined /
        # first-seen bound how long silence has been observed.
        signals: list[tuple[float, str]] = []
        if member["last_group_activity_at"]:
            signals.append((member["last_group_activity_at"],
                            "last group activity ("
                            + (member["last_group_activity_kind"]
                               or "observed") + ")"))
        if member["account_last_seen_at"]:
            signals.append((member["account_last_seen_at"],
                            "account last-seen (platform)"))
        if signals:
            last, basis = max(signals)
            evidence["basis"] = basis
            evidence["last_activity_at"] = last
            evidence["days_inactive"] = int((now - last) // _DAY_S)
            if now - last > window_s:
                return "candidate", evidence
            evidence["reason"] = "active within the window"
            return "active", evidence
        # No activity signal at all.  A last-seen class can rescue,
        # never convict.
        kind = member["account_last_seen_class"]
        rescued = kind in ("online", "recently") or (
            kind == "last_week" and days >= 7) or (
            kind == "last_month" and days >= 30)
        if rescued:
            evidence["basis"] = f"account last-seen class: {kind}"
            evidence["reason"] = ("platform last-seen class proves "
                                  "recent activity")
            return "active", evidence
        # Silence observed since a known presence bound (join, or
        # registration by reconcile/backfill) for longer than the
        # window IS positive evidence — the silent member case.
        bound = member["joined_at"] or member["first_seen_at"]
        bound_basis = ("joined, no group activity since"
                       if member["joined_at"] else
                       "registered "
                       f"({member['registered_via'] or 'observed'}), "
                       "no group activity since")
        if bound and now - bound > window_s:
            evidence["basis"] = bound_basis
            evidence["last_activity_at"] = bound
            evidence["days_inactive"] = int((now - bound) // _DAY_S)
            return "candidate", evidence
        reasons = []
        if member["last_group_activity_unknown_reason"]:
            reasons.append(
                member["last_group_activity_unknown_reason"])
        if member["account_last_seen_unknown_reason"]:
            reasons.append(
                member["account_last_seen_unknown_reason"])
        if bound:
            reasons.append(
                f"known present only since registration — the "
                f"{days}d window has not elapsed under observation "
                "yet, so inactivity cannot be judged")
        else:
            reasons.append("no join, activity, or last-seen "
                           "evidence at all")
        evidence["basis"] = "unknown"
        evidence["last_activity_at"] = None
        evidence["days_inactive"] = None
        evidence["reason"] = "; ".join(reasons)
        return "unknown", evidence

    def rminactive(self, group_key: str, days: int = 90, *,
                   confirm_token: str | None = None,
                   remover: Callable[[str, dict[str, Any]], Any]
                   | None = None,
                   actor: str = "",
                   include_admins: bool = False,
                   include_bots: bool = False,
                   include_owner: bool = False,
                   include_deleted: bool = False,
                   self_ids: Iterable[str] = (),
                   at: float | None = None) -> dict[str, Any]:
        """The ``/rminactive`` core.

        Dry-run by default: classifies every registered present
        member, reports coverage + unknowns, and (when candidates
        exist) mints a single-use confirm plan whose token rides
        the declared button action.  With ``confirm_token`` +
        ``remover`` it executes exactly that plan: each candidate
        is re-validated at act time, claimed in the audit ledger
        before the remover runs, and audited exactly once.
        Re-confirming a consumed plan replays its recorded
        outcome; the remover is never called twice for one plan.

        Verdict honesty: with incomplete coverage and no
        candidates the verdict is ``unknown`` — never
        "no inactive members"."""
        now = self._now(at)
        days = max(1, min(3650, int(days)))
        if confirm_token is not None:
            return self._execute_plan(
                group_key, confirm_token, remover=remover,
                actor=actor, days=days, now=now,
                include_admins=include_admins,
                include_bots=include_bots,
                include_owner=include_owner,
                include_deleted=include_deleted,
                self_ids={str(s) for s in self_ids})
        coverage = self.coverage(group_key)
        buckets: dict[str, list[dict[str, Any]]] = {
            "candidates": [], "deleted": [], "unknown": [],
            "exempt": [], "active": []}
        for member in self.members(group_key):
            bucket, evidence = self._classify_inactive(
                member, days=days, now=now,
                include_admins=include_admins,
                include_bots=include_bots,
                include_owner=include_owner,
                include_deleted=include_deleted,
                self_ids={str(s) for s in self_ids})
            key = "candidates" if bucket == "candidate" else bucket
            buckets[key].append(evidence)
        for rows in buckets.values():
            rows.sort(key=lambda e: (-(e.get("days_inactive") or 0),
                                     e["label"].lower()))
        plan_id = token = ""
        if buckets["candidates"]:
            plan_id = "plan_" + secrets.token_hex(8)
            token = secrets.token_urlsafe(18)
            with self._lock:
                self._ensure_group(group_key, now)
                self._db.execute(
                    "INSERT INTO removal_plans(plan_id, group_key,"
                    " days, token_hash, candidates_json,"
                    " flags_json, status,"
                    " created_at, expires_at, actor)"
                    " VALUES(?,?,?,?,?,?,'pending',?,?,?)",
                    (plan_id, group_key, days,
                     hashlib.sha256(token.encode()).hexdigest(),
                     json.dumps([c["canonical_id"]
                                 for c in buckets["candidates"]]),
                     json.dumps({
                         "include_admins": include_admins,
                         "include_bots": include_bots,
                         "include_owner": include_owner,
                         "include_deleted": include_deleted}),
                     now, now + _PLAN_TTL_S, actor))
                self._db.commit()
        if buckets["candidates"]:
            verdict = "candidates_found"
        elif not coverage["complete"] or buckets["unknown"]:
            verdict = "unknown"
        else:
            verdict = "none_inactive"
        return {
            "ok": True, "dry_run": True, "group_key": group_key,
            "days": days, "verdict": verdict,
            "coverage": coverage,
            "scanned_known": coverage["known"],
            "roster_total": coverage["roster_total"],
            "unknown_count": coverage["unknown_count"],
            "unknown_label": coverage["unknown_label"],
            "candidates": buckets["candidates"],
            "deleted": buckets["deleted"],
            "unknown": buckets["unknown"],
            "exempt": buckets["exempt"],
            "active_count": len(buckets["active"]),
            "plan_id": plan_id, "confirm_token": token,
            "confirm_expires_at": now + _PLAN_TTL_S if token
            else None,
        }

    def cancel_plan(self, group_key: str, confirm_token: str, *,
                    at: float | None = None) -> dict[str, Any]:
        now = self._now(at)
        token_hash = hashlib.sha256(
            str(confirm_token or "").encode()).hexdigest()
        with self._lock:
            cur = self._db.execute(
                "UPDATE removal_plans SET status='cancelled'"
                " WHERE group_key=? AND token_hash=?"
                " AND status='pending'",
                (group_key, token_hash))
            self._db.commit()
            return {"ok": cur.rowcount > 0, "cancelled":
                    cur.rowcount > 0, "at": now}

    def _execute_plan(self, group_key: str, confirm_token: str, *,
                      remover: Any, actor: str, days: int,
                      now: float, include_admins: bool,
                      include_bots: bool, include_owner: bool,
                      include_deleted: bool,
                      self_ids: set[str]) -> dict[str, Any]:
        token_hash = hashlib.sha256(
            str(confirm_token or "").encode()).hexdigest()
        with self._lock:
            plan = self._db.execute(
                "SELECT * FROM removal_plans WHERE group_key=?"
                " AND token_hash=?",
                (group_key, token_hash)).fetchone()
            if plan is None:
                return {"ok": False, "dry_run": False,
                        "group_key": group_key,
                        "error": "confirm token not recognised — "
                                 "run /rminactive again for a "
                                 "fresh scan",
                        "removed": [], "failed": [],
                        "skipped": []}
            plan_id = str(plan["plan_id"])
            if plan["status"] == "executed":
                audit = self._plan_audit(plan_id)
                return {"ok": True, "dry_run": False,
                        "group_key": group_key, "plan_id": plan_id,
                        "already_executed": True,
                        "removed": [a for a in audit
                                    if a["outcome"] == "removed"],
                        "failed": [a for a in audit
                                   if a["outcome"] == "failed"],
                        "skipped": [a for a in audit
                                    if a["outcome"] == "skipped"],
                        "coverage": self.coverage(group_key)}
            if plan["status"] != "pending":
                return {"ok": False, "dry_run": False,
                        "group_key": group_key, "plan_id": plan_id,
                        "error": f"plan is {plan['status']} — run "
                                 "/rminactive again for a fresh "
                                 "scan",
                        "removed": [], "failed": [], "skipped": []}
            if now > float(plan["expires_at"]):
                self._db.execute(
                    "UPDATE removal_plans SET status='expired'"
                    " WHERE plan_id=?", (plan_id,))
                self._db.commit()
                return {"ok": False, "dry_run": False,
                        "group_key": group_key, "plan_id": plan_id,
                        "error": "confirm token expired — run "
                                 "/rminactive again for a fresh "
                                 "scan",
                        "removed": [], "failed": [], "skipped": []}
            if remover is None:
                return {"ok": False, "dry_run": False,
                        "group_key": group_key, "plan_id": plan_id,
                        "error": "no remover injected — nothing "
                                 "was removed",
                        "removed": [], "failed": [], "skipped": []}
            candidate_ids = json.loads(plan["candidates_json"]
                                       or "[]")
            # Consume the token before any act: exactly-once.
            self._db.execute(
                "UPDATE removal_plans SET status='executed',"
                " executed_at=?, actor=? WHERE plan_id=?",
                (now, actor, plan_id))
            self._db.commit()
        removed, failed, skipped = [], [], []
        for canonical in candidate_ids:
            member = self.member(group_key, canonical)
            if member is None or member["status"] != _PRESENT:
                outcome, reason = "skipped", "already out"
                self._audit_once(plan_id, group_key, canonical,
                                 outcome, reason, actor, now)
                skipped.append({"canonical_id": canonical,
                                "label": (member or {}).get(
                                    "label", "a member"),
                                "outcome": outcome,
                                "reason": reason})
                continue
            flags = json.loads(plan["flags_json"] or "{}")
            bucket, evidence = self._classify_inactive(
                member, days=int(plan["days"]), now=now,
                include_admins=bool(flags.get("include_admins")),
                include_bots=bool(flags.get("include_bots")),
                include_owner=bool(flags.get("include_owner")),
                include_deleted=bool(flags.get("include_deleted")),
                self_ids=self_ids)
            if bucket != "candidate":
                reason = evidence.get("reason") or (
                    "no longer inactive at act time")
                self._audit_once(plan_id, group_key, canonical,
                                 "skipped", reason, actor, now)
                skipped.append({**evidence, "outcome": "skipped",
                                "reason": reason})
                continue
            # Claim in the ledger before the platform act.
            if not self._audit_once(plan_id, group_key, canonical,
                                    "removing", "", actor, now):
                skipped.append({**evidence, "outcome": "skipped",
                                "reason": "already claimed by "
                                          "this plan"})
                continue
            try:
                out = remover(group_key, member)
                ok = bool(out.get("ok")) if isinstance(out, dict) \
                    else bool(out)
                error = str(out.get("error") or "") \
                    if isinstance(out, dict) else ""
            except Exception as exc:  # noqa: BLE001 - audited
                ok, error = False, str(exc)
            if ok:
                with self._lock:
                    self._db.execute(
                        "UPDATE memberships SET status='kicked',"
                        " left_at=?, updated_at=? WHERE group_key=?"
                        " AND canonical_id=?",
                        (now, now, group_key, canonical))
                    self._db.execute(
                        "UPDATE removal_audit SET outcome='removed',"
                        " at=? WHERE plan_id=? AND canonical_id=?",
                        (now, plan_id, canonical))
                    self._db.commit()
                removed.append({**evidence, "outcome": "removed"})
            else:
                with self._lock:
                    self._db.execute(
                        "UPDATE removal_audit SET outcome='failed',"
                        " reason=?, at=? WHERE plan_id=?"
                        " AND canonical_id=?",
                        (error or "platform refused", now, plan_id,
                         canonical))
                    self._db.commit()
                failed.append({**evidence, "outcome": "failed",
                               "reason": error
                               or "platform refused"})
        return {"ok": True, "dry_run": False,
                "group_key": group_key, "plan_id": plan_id,
                "already_executed": False,
                "removed": removed, "failed": failed,
                "skipped": skipped,
                "coverage": self.coverage(group_key)}

    def _audit_once(self, plan_id: str, group_key: str,
                    canonical: str, outcome: str, reason: str,
                    actor: str, now: float) -> bool:
        """Insert the audit row; False when the (plan, member) pair
        was already claimed — the exactly-once gate."""
        with self._lock:
            try:
                self._db.execute(
                    "INSERT INTO removal_audit(plan_id, group_key,"
                    " canonical_id, outcome, reason, actor, at)"
                    " VALUES(?,?,?,?,?,?,?)",
                    (plan_id, group_key, canonical, outcome, reason,
                     actor, now))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                self._db.rollback()
                return False

    def _plan_audit(self, plan_id: str) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT * FROM removal_audit WHERE plan_id=?"
            " ORDER BY at, canonical_id", (plan_id,)).fetchall()
        out = []
        for row in rows:
            member = self.member(str(row["group_key"]),
                                 str(row["canonical_id"]))
            out.append({
                "canonical_id": row["canonical_id"],
                "label": (member or {}).get("label", "a member"),
                "outcome": row["outcome"],
                "reason": row["reason"] or "",
                "actor": row["actor"] or "", "at": row["at"]})
        return out

    def removal_audit(self, group_key: str) -> list[dict[str, Any]]:
        """The durable removal ledger for a group (newest last)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT plan_id FROM removal_audit"
                " WHERE group_key=? GROUP BY plan_id"
                " ORDER BY MIN(at)", (group_key,)).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                out.extend(self._plan_audit(str(row["plan_id"])))
            return out


def declared_actions(result: Mapping[str, Any]
                     ) -> list[list[tuple[str, str]]]:
    """Button rows for a dry-run result — declared actions only:
    confirm (carrying the single-use token) and cancel.  No
    candidates, no buttons."""
    if not result.get("dry_run") or not result.get("candidates") \
            or not result.get("confirm_token"):
        return []
    token = str(result["confirm_token"])
    n = len(result["candidates"])  # type: ignore[arg-type]
    return [[(f"🧹 Remove {n} inactive",
              f"rminactive confirm {token}"),
             ("Cancel", f"rminactive cancel {token}")]]


def render_rminactive(result: Mapping[str, Any]) -> str:
    """Group-facing text.  Coverage first, unknowns named, phone
    and internal ids never rendered.  Incomplete coverage with no
    candidates reads *unknown*, never "no inactive members"."""
    days = result.get("days")
    cov = result.get("coverage") or {}
    known = cov.get("known", result.get("scanned_known", 0))
    total = cov.get("roster_total")
    total_txt = str(total) if total is not None else "unknown"
    lines = [f"🧹 Inactive scan — window {days}d",
             f"coverage: scanned {known} known member(s) of "
             f"roster {total_txt}"
             + (f" via {cov['source']}" if cov.get("source")
                else "")]
    if not cov.get("complete"):
        lines.append("⚠ coverage incomplete — "
                     + (cov.get("note")
                        or "the full roster is not known")
                     + f"; unregistered members: "
                       f"{cov.get('unknown_label', 'unknown')}")
    if not result.get("dry_run"):
        removed = result.get("removed") or []
        failed = result.get("failed") or []
        skipped = result.get("skipped") or []
        if result.get("error"):
            lines.append(str(result["error"]))
        lines.append(f"{len(removed)} removed · {len(failed)} "
                     f"failed · {len(skipped)} skipped")
        for row in removed[:20]:
            lines.append(f"✓ {row['label']} — removed")
        for row in failed[:10]:
            lines.append(f"✗ {row['label']} — "
                         f"{row.get('reason') or 'refused'}")
        for row in skipped[:10]:
            lines.append(f"— {row['label']} skipped: "
                         f"{row.get('reason') or ''}")
        lines.append("kicked, not banned — every outcome is in "
                     "the removal audit.")
        return "\n".join(lines)
    candidates = result.get("candidates") or []
    unknown = result.get("unknown") or []
    deleted = result.get("deleted") or []
    exempt = result.get("exempt") or []
    if candidates:
        lines.append(f"inactive past {days}d: {len(candidates)}")
        for c in candidates[:20]:
            silent = " · never texted" \
                if c.get("silent_never_texted") else ""
            lines.append(
                f"• {c['label']} — {c.get('days_inactive')}d "
                f"({c.get('basis')}){silent}")
        if len(candidates) > 20:
            lines.append(f"… and {len(candidates) - 20} more")
    elif result.get("verdict") == "unknown":
        lines.append(
            "inactive past "
            f"{days}d: unknown — I cannot truthfully say there "
            "are none: "
            + ("coverage is incomplete"
               if not cov.get("complete") else
               f"{len(unknown)} member(s) cannot be judged yet"))
    else:
        lines.append(f"inactive past {days}d: none — full roster "
                     "scanned, everyone judged")
    if deleted:
        lines.append(f"deleted accounts: {len(deleted)} "
                     "(separate from inactivity)")
        for c in deleted[:10]:
            lines.append(f"• {c['label']} — account deleted")
    if unknown:
        lines.append(f"couldn't judge: {len(unknown)} — never "
                     "removed on a guess")
        for c in unknown[:10]:
            lines.append(f"• {c['label']} — {c.get('reason')}")
    if exempt:
        lines.append(f"exempt: {len(exempt)} (owner / admins / "
                     "bots / self)")
    lines.append(f"active within window: "
                 f"{result.get('active_count', 0)}")
    if candidates:
        lines.append("dry run — nothing removed. Confirm with "
                     "the button to remove exactly these.")
    return "\n".join(lines)
