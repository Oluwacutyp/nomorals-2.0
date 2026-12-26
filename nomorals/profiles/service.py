"""Profile service — the one front door chat / CLI / brain share.

A Profile is a view over a person:

* ``owner`` / ``devon`` — stored records (``ProfileStore``).
* ``<person_id>`` (kind ``member``) — a view over a family roster
  member: roster fields from ``members.json`` merged with the
  member's per-person settings from their family ``profile.json``
  (read through :class:`~nomorals.family.store.PerPersonStore` —
  the dead read-side, now wired, with the same requester/visibility
  enforcement as ``get_item``/``list_items``).
* ``custom:<slug>`` — a standalone stored profile.

The active profile is per ``chat_key`` (``chat_profiles`` table,
default ``owner``). Switching is owner-only at every surface; the
service itself takes no caller trust — surfaces gate, the service
validates the profile exists.

Stdlib + sibling imports only (profiles is layer L2).
"""

from __future__ import annotations

import contextlib
import os
import re
import time
from pathlib import Path
from typing import Any

from .store import (
    DEFAULT_DEVON_PROFILE_ID,
    DEFAULT_OWNER_PROFILE_ID,
    Profile,
    ProfileStore,
    ProfileStoreError,
    _home_base,
    validate_profile_id,
)

__all__ = [
    "ProfileService",
    "default_db_path",
    "render_profile",
    "render_profiles",
    "profile_buttons",
]

_CUSTOM_RE = re.compile(r"^custom:[a-z0-9][a-z0-9._-]{0,62}$")


def _learn(action: str, success: bool, *, detail: str = "",
           status: str | None = None) -> None:
    """True-label department learning, fail-open (never breaks a turn)."""
    try:
        from .department import record_outcome

        record_outcome(action, success, detail=detail[:200],
                       status=status)
    except Exception:  # noqa: BLE001 — learning is fail-open
        pass


def _real_home(value: Any) -> Path | None:
    """A real str/Path home, or None — garbage/mock attributes
    never stringify into a directory nobody chose."""
    if isinstance(value, (str, Path)) and str(value).strip() \
            and "\x00" not in str(value):
        return Path(os.path.expanduser(str(value).strip()))
    return None


def _home_of(context: Any = None, home: Any = None) -> Path:
    """Explicit home > context settings > NM_HOME > NOMORALS_HOME
    > ~/.nomorals.  Blank never means cwd (wave-230 root fix);
    an explicit garbage home refuses by name."""
    if home is not None:
        resolved = _real_home(home)
        if resolved is None:
            raise ValueError("home must be a non-blank path")
        return resolved
    settings = getattr(context, "settings", None) \
        if context is not None else None
    for attr in ("home_path", "home", "workspace_dir"):
        resolved = _real_home(getattr(settings, attr, None))
        if resolved is not None:
            return resolved
    resolved = _real_home(getattr(context, "home", None))
    if resolved is not None:
        return resolved
    return _home_base(None)


def default_db_path(context: Any = None, home: Any = None) -> Path:
    """``<home>/data/nomorals.db`` — the main database the
    per-chat active-profile switches live in (the old
    ``data/devon.db`` named a file nothing else opens)."""
    return _home_of(context, home) / "data" / "nomorals.db"


def _str_field(value: Any, label: str, *, default: str = "") -> str:
    if value is None:
        return default
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    return value


def _chain_field(value: Any) -> list[str]:
    """fallback_chain: a list of provider tokens — a bare string
    refuses instead of char-splitting into one-letter providers."""
    if value is None:
        return []
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValueError(
            "fallback_chain must be a list of strings, "
            "not a bare string")
    out: list[str] = []
    for entry in value:
        if not isinstance(entry, str):
            raise ValueError("fallback_chain must be a list of strings")
        token = entry.strip().lower()
        if token and token not in out:
            out.append(token)
    return out


def _validate_settings(*, locale: str, timezone: str,
                       provider: str, verbosity: str,
                       fallback_chain: list[str]) -> None:
    """Settings shape, validated before any store is touched."""
    probe = Profile(
        id="custom:probe", name="Probe", kind="custom",
        locale=locale, timezone=timezone, provider=provider,
        fallback_chain=list(fallback_chain), verbosity=verbosity)
    from .store import _validate_profile

    _validate_profile(probe)


def _sanitize_error(message: str) -> str:
    """Strip filesystem paths / quoted values from an error."""
    cleaned = re.sub(r"/(?:[\w.\-]+/)+[\w.\-]*", "<path>", message)
    cleaned = re.sub(r"'[^']*'", "'<value>'", cleaned)
    return cleaned[:300]


class ProfileService:
    """Profiles over the owner record, Devon, and the family roster."""

    def __init__(self, store: ProfileStore | None = None, *,
                 db: Any = None, context: Any = None,
                 home: Any = None, db_path: str | Path | None = None) -> None:
        self._home = _home_of(context, home)
        if store is not None and not isinstance(store, ProfileStore):
            raise ValueError("store must be a ProfileStore")
        self.store = store if store is not None \
            else ProfileStore(home=self._home)
        self.db = db if db is not None else getattr(context, "db", None)
        self.context = context
        if db_path is not None and _real_home(db_path) is None:
            raise ValueError("db_path must be a non-blank path")
        self._db_path = db_path

    @classmethod
    def from_context(cls, context: Any = None) -> "ProfileService":
        return cls(context=context)

    # ── member views (family roster + profile.json) ──────────────
    def _family_root(self) -> Path:
        return self._home / "family"

    def _household(self) -> Any | None:
        """The household, or None when no family root exists yet.

        Reads create nothing (wave-230 root fix: Household()
        mkdirs its root, so merely listing profiles used to
        create ``family/`` — and with no home it rooted at
        ``~/.devon/family``, a different tenant than the store).
        A symlinked family root or roster is refused by name.
        """
        root = self._family_root()
        if root.is_symlink() or (root / "members.json").is_symlink():
            raise ProfileStoreError(
                "family roster is a symlink — refused, nothing "
                "read or written through it")
        if not root.is_dir():
            return None
        from ..family.members import Household

        return Household(root)

    def _roster(self, household: Any) -> dict[str, Any]:
        """Roster rows, corrupt named — never silently empty."""
        try:
            members = household._load_members()
        except Exception:
            raise ProfileStoreError(
                "household roster is corrupt — named here, "
                "never read as an empty household") from None
        if not isinstance(members, dict) or any(
                not isinstance(pid, str)
                or not isinstance(record, dict)
                for pid, record in members.items()):
            raise ProfileStoreError(
                "household roster is corrupt — named here, "
                "never read as an empty household")
        return members

    def _member_settings(self, household: Any,
                         person_id: str) -> dict[str, Any]:
        """A member's profile.json settings, strictly typed.

        Corrupt or garbage-typed settings are named corrupt —
        the old read folded them into ``{}`` and the next write
        then clobbered the member's real settings with the
        empty merge.  A symlinked person dir/profile refuses.
        """
        root = self._family_root()
        person_dir = root / person_id
        if person_dir.is_symlink() or \
                (person_dir / "profile.json").is_symlink():
            raise ProfileStoreError(
                "member profile is a symlink — refused, nothing "
                "read or written through it")
        try:
            raw = household.store.get_profile(
                person_id, requester_id="owner",
                requester_role="owner")
        except PermissionError:
            raise
        except Exception:
            raise ProfileStoreError(
                "member profile settings are corrupt — named "
                "here, never read as empty or overwritten") from None
        if raw is None:
            return {}
        if not isinstance(raw, dict):
            raise ProfileStoreError(
                "member profile settings are corrupt — named "
                "here, never read as empty or overwritten")
        for key in ("locale", "timezone", "provider", "verbosity",
                    "display_name", "role"):
            if key in raw and not isinstance(raw[key], str):
                raise ProfileStoreError(
                    "member profile settings are corrupt — named "
                    "here, never read as empty or overwritten")
        chain = raw.get("fallback_chain", [])
        if isinstance(chain, str) or not isinstance(chain, list) \
                or any(not isinstance(c, str) for c in chain):
            raise ProfileStoreError(
                "member profile settings are corrupt — named "
                "here, never read as empty or overwritten")
        for key in ("created_ts", "updated_ts"):
            value = raw.get(key, 0.0)
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)):
                raise ProfileStoreError(
                    "member profile settings are corrupt — named "
                    "here, never read as empty or overwritten")
        return raw

    def _member_profile(self, person_id: str,
                        roster: dict[str, Any] | None = None) -> Profile | None:
        """A member's profile view, or None when not on the roster."""
        household = self._household()
        if household is None:
            return None
        members = self._roster(household)
        record = (roster if roster is not None
                  else members.get(person_id))
        if record is None or record.get("status") != "active":
            return None
        for key in ("display_name", "locale"):
            if key in record and not isinstance(record[key], str):
                raise ProfileStoreError(
                    "household roster is corrupt — named here, "
                    "never read as an empty household")
        created = record.get("created_ts", 0.0)
        updated = record.get("updated_ts", 0.0)
        if any(isinstance(v, bool) or not isinstance(v, (int, float))
               for v in (created, updated)):
            raise ProfileStoreError(
                "household roster is corrupt — named here, "
                "never read as an empty household")
        settings = self._member_settings(household, person_id)
        return Profile(
            id=person_id,
            name=str(record.get("display_name") or person_id),
            kind="member",
            locale=str(settings.get("locale")
                       or record.get("locale") or ""),
            timezone=str(settings.get("timezone") or ""),
            provider=str(settings.get("provider") or "")
            .strip().lower(),
            fallback_chain=[c.strip().lower() for c in
                            settings.get("fallback_chain") or []
                            if c.strip()],
            verbosity=str(settings.get("verbosity") or "")
            .strip().lower(),
            person_id=person_id,
            created_ts=float(created or 0.0),
            updated_ts=float(settings.get("updated_ts")
                             or updated or 0.0),
        )

    # ── reads ────────────────────────────────────────────────────
    def list_profiles(self) -> list[Profile]:
        """Stored profiles + live member views (owner first).

        A corrupt store/roster/settings file is named (raised),
        never folded into a smaller fabricated list.
        """
        unreadable = self.store.unreadable()
        if unreadable:
            raise ProfileStoreError(unreadable)
        out = list(self.store.list())
        seen = {p.id for p in out}
        household = self._household()
        if household is not None:
            for pid, record in sorted(self._roster(household).items()):
                if record.get("status") != "active" or pid in seen:
                    continue
                view = self._member_profile(pid, roster=record)
                if view is not None:
                    out.append(view)
        return out

    def get_profile(self, profile_id: str) -> Profile | None:
        """One profile by id: stored record, else member view."""
        pid = validate_profile_id(profile_id)
        unreadable = self.store.unreadable()
        if unreadable:
            raise ProfileStoreError(unreadable)
        stored = self.store.get(pid)
        if stored is not None:
            return stored
        return self._member_profile(pid)

    def resolve(self, profile_id: str = "") -> Profile:
        """The profile for an id, or the owner default when unknown.

        Fail-open: a malformed stored id (corrupt chat_profiles row,
        a deleted member, garbage type) resolves to owner instead
        of raising into the turn — per-turn resolution must never
        crash the chat.  This is the one deliberate fail-open;
        every named surface (query/brain/chat/CLI) refuses or
        names corruption instead of using resolve().
        """
        pid = profile_id.strip() if isinstance(profile_id, str) else ""
        try:
            found = self.get_profile(pid or DEFAULT_OWNER_PROFILE_ID)
        except Exception:  # noqa: BLE001 — per-turn fail-open
            found = None
        if found is not None:
            return found
        try:
            owner = self.store.get(DEFAULT_OWNER_PROFILE_ID)
        except Exception:  # noqa: BLE001
            owner = None
        return owner or Profile(
            id=DEFAULT_OWNER_PROFILE_ID, name="Owner", kind="owner")

    # ── active profile per chat ──────────────────────────────────
    def active_profile_id(self, chat_key: str = "") -> str:
        """The active profile id for a chat ("" = owner default)."""
        if self.db is None or not isinstance(chat_key, str) \
                or not chat_key.strip():
            return ""
        try:
            from ..partner.chat_profile import get_active_profile_id
            return get_active_profile_id(self.db, chat_key)
        except Exception:  # noqa: BLE001 - no stored profile, owner default
            return ""

    def active_profile(self, chat_key: str = "") -> Profile:
        """The resolved active profile for a chat (default owner)."""
        return self.resolve(self.active_profile_id(chat_key))

    def switch(self, chat_key: str, profile_id: str) -> Profile:
        """Set a chat's active profile. The profile must exist; an
        unknown id refuses instead of silently landing on owner.
        Errors name the failure, never echo ids or the chat key."""
        if not isinstance(chat_key, str) or not chat_key.strip() \
                or any(ord(c) < 32 for c in chat_key):
            raise ValueError("switch needs a chat to switch in")
        profile = self.get_profile(profile_id)
        if profile is None:
            _learn("switch", False, detail="unknown profile",
                   status="errored")
            raise KeyError("no such profile")
        if self.db is None:
            _learn("switch", False, detail="no database",
                   status="errored")
            raise RuntimeError("no database — cannot store the switch")
        from ..partner.chat_profile import set_active_profile_id
        set_active_profile_id(self.db, chat_key, profile.id)
        _learn("switch", True, detail=f"kind={profile.kind}")
        return profile

    # ── creation ─────────────────────────────────────────────────
    def create_profile(self, name: str, *, kind: str = "custom",
                       person_id: str = "", locale: str = "",
                       timezone: str = "", provider: str = "",
                       fallback_chain: list[str] | None = None,
                       verbosity: str = "") -> Profile:
        """Create a profile.

        ``kind="member"`` needs a roster ``person_id`` — the settings
        are written into that member's family ``profile.json``
        (merged with what is already there), and the profile itself
        stays a view, never a stored duplicate.  ``kind="custom"``
        stores a record (id ``custom:<slug>``); owner/devon already
        exist and are not re-creatable.  Validation runs before
        anything is touched; garbage types and a bare-string
        fallback_chain refuse by name, values never echoed.
        """
        name = _str_field(name, "name").strip()
        if not name:
            raise ValueError("create needs a name")
        kind = _str_field(kind, "kind", default="custom") \
            .strip().lower() or "custom"
        if kind not in ("member", "custom"):
            raise ValueError(
                "create makes member or custom profiles — "
                "owner and devon already exist")
        person_id = _str_field(person_id, "person_id").strip()
        locale = _str_field(locale, "locale").strip()
        timezone = _str_field(timezone, "timezone").strip()
        provider = _str_field(provider, "provider").strip().lower()
        verbosity = _str_field(verbosity, "verbosity").strip().lower()
        chain = _chain_field(fallback_chain)
        # Validate settings shape before touching any store.
        _validate_settings(locale=locale, timezone=timezone,
                           provider=provider, verbosity=verbosity,
                           fallback_chain=chain)
        now = time.time()
        if kind == "member":
            if not person_id:
                raise ValueError("a member profile needs person_id")
            pid = validate_profile_id(person_id)
            household = self._household()
            if household is None:
                raise KeyError("no household member matches")
            members = self._roster(household)
            if pid not in members or \
                    members[pid].get("status") != "active":
                raise KeyError("no active household member matches")
            # Corrupt existing settings refuse here (named) —
            # never merged over with an empty dict.
            merged = dict(self._member_settings(household, pid))
            for key, value in (
                    ("locale", locale), ("timezone", timezone),
                    ("provider", provider),
                    ("verbosity", verbosity)):
                if value:
                    merged[key] = value
            if chain:
                merged["fallback_chain"] = chain
            merged["display_name"] = str(
                members[pid].get("display_name") or pid)
            household.store.put_profile(
                pid, merged, requester_id="owner",
                requester_role="owner")
            view = self._member_profile(pid, roster=members[pid])
            if view is None:  # pragma: no cover - roster just checked
                raise RuntimeError("member vanished mid-create")
            _learn("create", True, detail="kind=member")
            return view
        if person_id:
            validate_profile_id(person_id)
        unreadable = self.store.unreadable()
        if unreadable:
            raise ProfileStoreError(unreadable)
        import unicodedata

        folded = unicodedata.normalize("NFKD", name).encode(
            "ascii", "ignore").decode("ascii")
        slug = re.sub(r"[^a-z0-9]+", "_", folded.lower()).strip("_")
        if not slug:
            # A name with no ASCII-foldable letters still gets a
            # stable id (hash slug) instead of a refusal — the
            # owner's name is the owner's, in any script.
            import hashlib

            slug = "p" + hashlib.sha256(
                name.encode("utf-8")).hexdigest()[:12]
        slug = slug[:56].strip("_") or slug
        pid = f"custom:{slug}"
        if self.store.get(pid) is not None:
            suffix = 2
            while self.store.get(f"{pid}-{suffix}") is not None:
                suffix += 1
            pid = f"{pid}-{suffix}"
        created = self.store.put(Profile(
            id=pid, name=name, kind="custom",
            locale=locale, timezone=timezone, provider=provider,
            fallback_chain=chain, verbosity=verbosity,
            person_id=person_id,
            created_ts=now, updated_ts=now))
        _learn("create", True, detail="kind=custom")
        return created

    def delete_profile(self, profile_id: str) -> bool:
        """Delete a custom profile (built-ins and member views refuse)."""
        pid = validate_profile_id(profile_id)
        if not pid.startswith("custom:"):
            _learn("delete", False, detail="not custom",
                   status="denied")
            raise ValueError("only custom profiles can be deleted")
        unreadable = self.store.unreadable()
        if unreadable:
            raise ProfileStoreError(unreadable)
        deleted = self.store.delete(pid)
        _learn("delete", deleted,
               detail="" if deleted else "unknown profile",
               status=None if deleted else "errored")
        return deleted

    # ── update / search / bulk ───────────────────────────────────
    def update_profile(self, profile_id: str, *,
                       name: str | None = None,
                       locale: str | None = None,
                       timezone: str | None = None,
                       provider: str | None = None,
                       fallback_chain: list[str] | None = None,
                       verbosity: str | None = None) -> Profile:
        """Edit a profile's settings.  ``None`` = leave unchanged;
        ``""`` clears a setting back to the global default (a
        blank name refuses — a profile always has a name).
        Member profiles write through to their family
        ``profile.json``; their display name lives on the roster,
        so a member rename refuses by name instead of silently
        doing nothing.  Capability invariants hold: settings are
        preferences, never a capability cut.
        """
        fields: dict[str, Any] = {}
        for label, value in (("name", name), ("locale", locale),
                             ("timezone", timezone),
                             ("provider", provider),
                             ("verbosity", verbosity)):
            if value is not None:
                fields[label] = _str_field(value, label).strip()
        if "name" in fields and not fields["name"]:
            raise ValueError("a profile needs a name")
        if "provider" in fields:
            fields["provider"] = fields["provider"].lower()
        if "verbosity" in fields:
            fields["verbosity"] = fields["verbosity"].lower()
        chain = (_chain_field(fallback_chain)
                 if fallback_chain is not None else None)
        _validate_settings(
            locale=fields.get("locale", ""),
            timezone=fields.get("timezone", ""),
            provider=fields.get("provider", ""),
            verbosity=fields.get("verbosity", ""),
            fallback_chain=chain or [])
        profile = self.get_profile(profile_id)
        if profile is None:
            _learn("update", False, detail="unknown profile",
                   status="errored")
            raise KeyError("no such profile")
        if profile.kind == "member":
            if "name" in fields:
                raise ValueError(
                    "a member profile name lives on the household "
                    "roster — rename the member there")
            household = self._household()
            if household is None:
                raise KeyError("no household member matches")
            merged = dict(self._member_settings(
                household, profile.person_id))
            for key in ("locale", "timezone", "provider",
                        "verbosity"):
                if key in fields:
                    merged[key] = fields[key]
            if chain is not None:
                merged["fallback_chain"] = chain
            household.store.put_profile(
                profile.person_id, merged, requester_id="owner",
                requester_role="owner")
            view = self._member_profile(profile.person_id)
            if view is None:
                raise RuntimeError("member vanished mid-update")
            _learn("update", True, detail="kind=member")
            return view
        updated = Profile(
            id=profile.id,
            name=fields.get("name", profile.name),
            kind=profile.kind,
            locale=fields.get("locale", profile.locale),
            timezone=fields.get("timezone", profile.timezone),
            provider=fields.get("provider", profile.provider),
            fallback_chain=(list(profile.fallback_chain)
                            if chain is None else chain),
            verbosity=fields.get("verbosity", profile.verbosity),
            person_id=profile.person_id,
            created_ts=profile.created_ts,
            updated_ts=time.time())
        try:
            saved = self.store.put(updated)
        except ValueError:
            _learn("update", False, detail="validation refused",
                   status="errored")
            raise
        _learn("update", True, detail=f"kind={saved.kind}")
        return saved

    def search(self, query: str = "") -> list[Profile]:
        """Profiles matching free text across stored + member views."""
        if not isinstance(query, str):
            raise ValueError("search query must be a string")
        needle = query.strip().casefold()
        rows = self.list_profiles()
        if not needle:
            return rows
        return [p for p in rows if needle in " ".join(
            [p.id, p.name, p.kind, p.provider, p.locale,
             p.timezone, p.person_id]).casefold()]

    def switch_many(self, switches: list[dict[str, Any]]) -> dict[str, Any]:
        """Switch many chats in parallel lanes, per-chat isolation.

        Each row ``{chat_key, profile_id}``; a bad row is named by
        index and never sinks the batch.  A bare string refuses
        instead of char-splitting into fake rows.  Different
        chats are independent keys — no chat waits behind
        another's switch; the same chat serialises per-key.
        """
        if isinstance(switches, str) or not isinstance(
                switches, (list, tuple)):
            raise ValueError(
                "switches must be a list of mappings, "
                "not a bare string")
        rows = list(switches)
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("each switch must be a mapping")
            if set(row) - {"chat_key", "profile_id", "ref"}:
                raise ValueError("switch rows carry chat_key and "
                                 "profile_id only")
            if not isinstance(row.get("chat_key"), str) \
                    or not row["chat_key"].strip():
                raise ValueError("each switch needs a chat_key string")
            ref = row.get("profile_id", row.get("ref"))
            if not isinstance(ref, str) or not ref.strip():
                raise ValueError(
                    "each switch needs a profile_id string")
        from .department import parallel_map

        def one(row: dict[str, Any]) -> dict[str, Any]:
            chat_key = row["chat_key"]
            profile = self.switch(
                chat_key,
                row.get("profile_id") or row.get("ref") or "")
            return {"chat_key": chat_key, "profile_id": profile.id}

        results = parallel_map(
            one, rows, capture_errors=True,
            key=lambda r: r.get("chat_key")
            if isinstance(r, dict) else None)
        switched = [{"index": i, **r} for i, r in enumerate(results)
                    if isinstance(r, dict) and r.get("ok") is not False]
        errors = [{"index": i, "error": _sanitize_error(
            str(r.get("error") or "switch failed"))}
            for i, r in enumerate(results)
            if isinstance(r, dict) and r.get("ok") is False]
        _learn("switch_many", not errors,
               detail=f"{len(switched)}/{len(results)} switched",
               status=None if not errors else "errored")
        return {"ok": not errors, "switched": switched,
                "errors": errors}

    def status(self) -> dict[str, Any]:
        """Service status: counts by kind, store doctor, surface.

        A corrupt store/roster names itself here (``ok`` False)
        instead of reporting a fabricated healthy zero.
        """
        doctor = self.store.doctor()
        try:
            rows = self.list_profiles()
        except ProfileStoreError as exc:
            return {"ok": False, "profiles": 0, "by_kind": {},
                    "store": doctor, "has_db": self.db is not None,
                    "error": str(exc)}
        by_kind: dict[str, int] = {}
        for prof in rows:
            by_kind[prof.kind] = by_kind.get(prof.kind, 0) + 1
        return {"ok": bool(doctor.get("ok")), "profiles": len(rows),
                "by_kind": by_kind, "store": doctor,
                "has_db": self.db is not None}

    # ── per-turn resolution ──────────────────────────────────────
    def profile_for_turn(self, chat_key: str = "") -> Profile:
        """The active profile for one turn (owner when nothing stored)."""
        return self.active_profile(chat_key)


def _clean_text(value: Any) -> str:
    """One-line display text: control chars/newlines in a name
    or setting never break the frame or forge extra lines."""
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value)).strip()


def _setting_lines(profile: Profile) -> list[str]:
    settings = profile.settings()
    if not settings:
        return ["  settings: (global defaults — nothing overridden)"]
    labels = {"locale": "locale", "timezone": "timezone",
              "provider": "model/provider",
              "fallback_chain": "fallbacks",
              "verbosity": "verbosity"}
    lines = []
    for key, value in settings.items():
        label = labels.get(key, key)
        shown = ", ".join(value) if isinstance(value, list) else value
        lines.append(f"  {label}: {_clean_text(shown)}")
    return lines


def render_profile(profile: Profile, *, active: bool = False) -> str:
    """The designed frame for one profile (copyable switch command)."""
    marker = " ● active here" if active else ""
    lines = ["╭─ 👤 ─────────────────────────────",
             f"│ {_clean_text(profile.name)} (id {profile.id}){marker}",
             f"│ kind: {profile.kind}"
             + (f" · person: {profile.person_id}"
                if profile.person_id else ""),
             "├──────────────────────────────────"]
    lines.extend(_setting_lines(profile))
    lines.append("├──────────────────────────────────")
    lines.append(f"│ switch: `/profile switch {profile.id}`")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def render_profiles(profiles: list[Profile], *,
                    active_id: str = "") -> str:
    """The designed frame for the profile list."""
    lines = ["╭─ 👤 ─────────────────────────────",
             f"│ profiles ({len(profiles)})",
             "├──────────────────────────────────"]
    if not profiles:
        lines.append("│ no profiles yet")
        lines.append("│ create one: `/profile create <name>`")
    for p in profiles:
        mark = " ●" if p.id == active_id else ""
        settings = p.settings()
        detail = ""
        if settings.get("provider"):
            detail = f" · model {settings['provider']}"
        if settings.get("timezone"):
            detail += f" · {settings['timezone']}"
        lines.append(
            f"│  {_clean_text(p.name)} [{p.id}] ({p.kind})"
            f"{_clean_text(detail)}{mark}")
        lines.append(f"│     show: `/profile show {p.id}`"
                     f" · switch: `/profile switch {p.id}`")
    lines.append("├──────────────────────────────────")
    lines.append("│ `/profile list` · `/profile create <name>`")
    lines.append("╰──────────────────────────────────")
    return "\n".join(lines)


def profile_buttons(profiles: list[Profile]) -> list[dict[str, str]]:
    """Tappable per-profile buttons (each goes to its own profile)."""
    buttons = [
        {"label": f"👤 {_clean_text(p.name)}",
         "command": f"/profile show {p.id}"}
        for p in profiles
    ]
    buttons.append({"label": "👥 All profiles",
                    "command": "/profile list"})
    return buttons
